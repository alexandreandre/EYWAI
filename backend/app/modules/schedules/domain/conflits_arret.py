"""Heures saisies au réel un jour où le prévu est un arrêt ou une absence non travaillée.

Le moteur range dans les jours non travaillés tout jour prévu qui n'est pas
`travail` (`payroll.application.analyzer`), puis compte chaque heure réelle
de la semaine : une heure pointée un jour d'arrêt devient une heure travaillée,
souvent une heure sup, et l'arrêt n'est plus retenu ce jour-là. Constat du
30/09/2026 : une salariée en arrêt tout septembre en recevait 70,75 h à 50 %.

Ce module dit quels jours sont dans ce cas. La génération refuse de calculer
tant qu'il en reste, l'import des pointages les signale, l'écran les montre, et
le moteur écarte leurs heures du calcul (`ecarter_heures_en_conflit`) pour ce
qui ne passe pas par la garde.

Module pur : l'appelant fournit le prévu et le réel (avec `annee`/`mois` sur
chaque entrée quand plusieurs mois sont en jeu).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable, Mapping, Sequence

from app.shared.domain.absence_calendar import ABSENCE_CALENDAR_TYPES

#: Absences que le moteur traite comme non travaillées, en plus des arrêts
#: (tout type qui commence par `arret`, comme dans `calcul_brut`) :
#: - ce qu'écrit la validation d'une absence (`ABSENCE_CALENDAR_TYPES`) ;
#: - les absences que `calcul_brut._est_une_absence` retient ;
#: - les suspensions sans salaire qui réduisent le plafond (`calcul_cotisations`).
#: Restent hors conflit : `travail`/`work`, `weekend`, `repos` et `ferie` (y
#: travailler se paie), et `absence_justifiee`, que le moteur paie comme des
#: heures faites (reprises DSN, souvent partielles).
TYPES_ABSENCE_NON_TRAVAILLEE: frozenset[str] = frozenset(
    ABSENCE_CALENDAR_TYPES
    | {"absence_non_remuneree", "sans_solde", "conge_sans_solde"}
)
_PREFIXES_NON_TRAVAILLES = ("arret", "absence_injustifiee")
#: Jours qu'un arrêt couvre sans que sa validation les retype
#: (`absences.infrastructure.providers.CalendarUpdateProvider`).
TYPES_NON_OUVRES_D_UN_ARRET: frozenset[str] = frozenset({"weekend", "repos", "ferie"})

#: Statut d'une demande d'absence validée (`absences.domain.enums.AbsenceStatus`).
_STATUT_VALIDE = "validated"

#: Type d'arrêt du mi-temps thérapeutique (`absences.domain.nature_arret`) : le
#: salarié travaille une partie du jour d'arrêt. Ses heures ne sont pas en
#: conflit : la garde, l'écran et l'import ne les refusent pas, et le moteur les
#: paie (`payroll.engine.mi_temps_therapeutique`, TPT-b). L'alerte critique de
#: TPT-a (`alerte_mi_temps_therapeutique`) ne reste que pour les bulletins
#: calculés avant.
TYPE_MI_TEMPS_THERAPEUTIQUE = "mi_temps_therapeutique"

#: Code de l'alerte critique du bulletin qui couvre un mi-temps thérapeutique.
CODE_ALERTE_MI_TEMPS_THERAPEUTIQUE = "mi_temps_therapeutique_non_paye"

_MOIS = (
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
)

_LIBELLES = {
    "conges_payes": "congés payés",
    "conge": "congé",
    "rtt": "RTT",
    "evenement_familial": "événement familial",
    "absence_payee": "absence payée par l'entreprise",
    "absence_non_remuneree": "absence non rémunérée",
    "sans_solde": "congé sans solde",
    "conge_sans_solde": "congé sans solde",
}


@dataclass(frozen=True)
class JourEnConflit:
    jour: int
    type_prevu: str
    heures_saisies: float
    annee: int | None = None
    mois: int | None = None
    #: Jour d'un mi-temps thérapeutique : seul le moteur le relève (heures
    #: écartées tant qu'il ne sait pas les payer), jamais la garde ni l'écran.
    mi_temps_therapeutique: bool = False

    def en_detail(self) -> dict[str, Any]:
        """Le jour tel que l'API le rend : `{annee, mois, jour, heures, type_prevu}`.

        `type_prevu` est le type d'absence en cause (pour un week-end d'arrêt, celui
        de l'arrêt) : l'écran décide « arrêt » ou « absence » d'après lui."""
        return {
            "annee": self.annee,
            "mois": self.mois,
            "jour": self.jour,
            "heures": self.heures_saisies,
            "type_prevu": self.type_prevu,
        }


def est_un_arret(type_jour: str | None) -> bool:
    return str(type_jour or "").startswith("arret")


def est_absence_non_travaillee(type_jour: str | None) -> bool:
    type_jour = str(type_jour or "")
    return type_jour in TYPES_ABSENCE_NON_TRAVAILLEE or type_jour.startswith(
        _PREFIXES_NON_TRAVAILLES
    )


def _demi_journee(entree: Mapping[str, Any]) -> bool:
    """Demi-journée d'absence : l'autre moitié a pu être travaillée."""
    try:
        quotite = float(entree.get("quotite_absence") or 1.0)
    except (TypeError, ValueError):
        return False
    return 0.0 < quotite < 1.0


def _jour_prevu_sans_heures(entree: Mapping[str, Any]) -> bool:
    """Le type prévu interdit toute heure : arrêt ou absence non travaillée,
    pas une demi-journée."""
    return est_absence_non_travaillee(entree.get("type")) and not _demi_journee(entree)


def _entier(valeur: Any) -> int | None:
    try:
        return int(valeur)
    except (TypeError, ValueError):
        return None


def _cle(entree: Mapping[str, Any]) -> tuple[int | None, int | None, int] | None:
    jour = _entier(entree.get("jour"))
    if jour is None:
        return None
    return _entier(entree.get("annee")), _entier(entree.get("mois")), jour


def _heures(valeur: Any) -> float:
    try:
        return float(valeur or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _jours_d_arret_valides(
    absences_validees: Iterable[Mapping[str, Any]] | None,
) -> dict[tuple[int, int, int], str]:
    """(année, mois, jour) → type d'arrêt, pour les arrêts validés."""
    jours: dict[tuple[int, int, int], str] = {}
    for absence in absences_validees or []:
        type_absence = str(absence.get("type") or "")
        if not est_un_arret(type_absence):
            continue
        if str(absence.get("status") or _STATUT_VALIDE) != _STATUT_VALIDE:
            continue
        for brut in absence.get("selected_days") or []:
            try:
                d = date.fromisoformat(str(brut)[:10])
            except ValueError:
                continue
            jours[(d.year, d.month, d.day)] = type_absence
    return jours


def _est_mi_temps_therapeutique(arret_type: Any) -> bool:
    return str(arret_type or "") == TYPE_MI_TEMPS_THERAPEUTIQUE


def _jours_de_mi_temps_valides(
    absences_validees: Iterable[Mapping[str, Any]] | None,
) -> set[tuple[int, int, int]]:
    """(année, mois, jour) des arrêts validés de type mi-temps thérapeutique."""
    jours: set[tuple[int, int, int]] = set()
    for absence in absences_validees or []:
        if not est_un_arret(str(absence.get("type") or "")):
            continue
        if not _est_mi_temps_therapeutique(absence.get("arret_type")):
            continue
        if str(absence.get("status") or _STATUT_VALIDE) != _STATUT_VALIDE:
            continue
        for brut in absence.get("selected_days") or []:
            try:
                d = date.fromisoformat(str(brut)[:10])
            except ValueError:
                continue
            jours.add((d.year, d.month, d.day))
    return jours


def jours_de_mi_temps_therapeutique(
    calendrier_prevu: list[dict],
    absences_validees: list[dict] | None = None,
) -> set[tuple[int | None, int | None, int]]:
    """Les jours prévus d'un mi-temps thérapeutique : `(annee, mois, jour)`.

    Le jour d'arrêt porte le type d'arrêt posé par la validation
    (`arret_type`) ; une demande validée de ce type le dit aussi, pour un jour
    dont le planning a perdu ses métadonnées (il faut alors des entrées datées).
    Seul un jour prévu en arrêt (ou week-end, repos, férié de l'arrêt) compte :
    un congé posé depuis sur ce jour reste un congé.
    """
    valides = _jours_de_mi_temps_valides(absences_validees)
    jours: set[tuple[int | None, int | None, int]] = set()
    for cle, entree in derniere_entree_par_jour(calendrier_prevu).items():
        type_jour = str(entree.get("type") or "")
        if not (est_un_arret(type_jour) or type_jour in TYPES_NON_OUVRES_D_UN_ARRET):
            continue
        annee, mois, jour = cle
        if _est_mi_temps_therapeutique(entree.get("arret_type")) or (
            annee is not None and mois is not None and (annee, mois, jour) in valides
        ):
            jours.add(cle)
    return jours


def derniere_entree_par_jour(
    calendrier_prevu: list[dict],
) -> dict[tuple[int | None, int | None, int], dict]:
    """`(annee, mois, jour)` → l'entrée prévue du jour. Un jour en double est
    jugé sur sa **dernière** entrée, comme la fusion du planning
    (`merge_planned_entries`) et la période à saisir (`_par_jour`)."""
    par_jour: dict[tuple[int | None, int | None, int], dict] = {}
    for entree in calendrier_prevu or []:
        if not isinstance(entree, dict):
            continue
        cle = _cle(entree)
        if cle is not None:
            par_jour[cle] = entree
    return par_jour


def jours_sans_heures(
    calendrier_prevu: list[dict],
    absences_validees: list[dict] | None = None,
    *,
    avec_mi_temps_therapeutique: bool = False,
) -> dict[tuple[int | None, int | None, int], str]:
    """Les jours prévus qui ne peuvent porter aucune heure réelle :
    `(annee, mois, jour)` → type d'absence en cause.

    - Le prévu est un arrêt ou une absence non travaillée (hors demi-journée) :
      son type.
    - Le prévu est un week-end, un repos ou un férié couvert par un **arrêt**
      validé de `absences_validees` (demandes `{type, status, selected_days}`) :
      le type de l'arrêt. La validation d'un arrêt ne retype pas ces jours, et
      les métadonnées qu'elle y pose ne survivent pas à une sauvegarde du
      planning : seule la demande validée dit qu'ils sont couverts. Il faut
      des entrées datées (`annee`, `mois`) pour les rapprocher.
    Les congés payés et les autres absences suivent le seul type prévu.

    Un jour de mi-temps thérapeutique (`jours_de_mi_temps_therapeutique`) n'en
    est pas : le salarié y travaille une partie du jour, et le moteur le paie
    (TPT-b). `avec_mi_temps_therapeutique` les ajoute pour qui doit les nommer.
    """
    arrets = _jours_d_arret_valides(absences_validees)
    interdits: dict[tuple[int | None, int | None, int], str] = {}
    for cle, entree in derniere_entree_par_jour(calendrier_prevu).items():
        if _jour_prevu_sans_heures(entree):
            interdits[cle] = str(entree["type"])
            continue
        annee, mois, jour = cle
        if (
            str(entree.get("type") or "") in TYPES_NON_OUVRES_D_UN_ARRET
            and annee is not None
            and mois is not None
            and (annee, mois, jour) in arrets
        ):
            interdits[cle] = arrets[(annee, mois, jour)]
    if not avec_mi_temps_therapeutique and interdits:
        for cle in jours_de_mi_temps_therapeutique(calendrier_prevu, absences_validees):
            interdits.pop(cle, None)
    return interdits


def _heures_par_jour(
    calendrier_reel: list[dict],
) -> dict[tuple[int | None, int | None, int], float]:
    """Les heures réelles de chaque jour, les entrées d'un même jour additionnées."""
    heures_par_cle: dict[tuple[int | None, int | None, int], float] = {}
    for entree in calendrier_reel or []:
        cle = _cle(entree)
        if cle is not None:
            heures_par_cle[cle] = round(
                heures_par_cle.get(cle, 0.0) + _heures(entree.get("heures_faites")), 2
            )
    return heures_par_cle


def jours_en_conflit(
    calendrier_prevu: list[dict],
    calendrier_reel: list[dict],
    absences_validees: list[dict] | None = None,
    *,
    avec_mi_temps_therapeutique: bool = False,
) -> list[JourEnConflit]:
    """Les jours de `jours_sans_heures` dont le réel porte des heures (> 0),
    triés par date. `type_prevu` est le type d'absence en cause : pour un
    week-end d'arrêt, le type de l'arrêt validé. Les jours de mi-temps
    thérapeutique n'y sont que pour le moteur (`avec_mi_temps_therapeutique`),
    marqués `mi_temps_therapeutique`."""
    interdits = jours_sans_heures(
        calendrier_prevu, absences_validees, avec_mi_temps_therapeutique=True
    )
    mi_temps = (
        jours_de_mi_temps_therapeutique(calendrier_prevu, absences_validees)
        if interdits
        else set()
    )
    heures_par_cle = _heures_par_jour(calendrier_reel)

    conflits = [
        JourEnConflit(
            cle[2],
            interdits[cle],
            heures,
            annee=cle[0],
            mois=cle[1],
            mi_temps_therapeutique=cle in mi_temps,
        )
        for cle, heures in heures_par_cle.items()
        if heures > 0
        and cle in interdits
        and (avec_mi_temps_therapeutique or cle not in mi_temps)
    ]
    return sorted(conflits, key=lambda c: (c.annee or 0, c.mois or 0, c.jour))


# --- Le filet du moteur ---


def arrets_necessaires(calendrier_prevu: list[dict], calendrier_reel: list[dict]) -> bool:
    """Vrai si des heures réelles tombent un jour prévu week-end, repos ou férié.

    Seuls les arrêts validés disent alors si ce jour est couvert par un arrêt
    (`jours_sans_heures`). Sinon le type prévu suffit à juger chaque jour, et
    l'appelant peut se passer de lire les arrêts.
    """
    prevu = derniere_entree_par_jour(calendrier_prevu)
    return any(
        heures > 0
        and str((prevu.get(cle) or {}).get("type") or "") in TYPES_NON_OUVRES_D_UN_ARRET
        for cle, heures in _heures_par_jour(calendrier_reel).items()
    )


def ecarter_heures_en_conflit(
    calendrier_prevu: list[dict],
    calendrier_reel: list[dict],
    absences_validees: list[dict] | None = None,
) -> tuple[list[dict], list[JourEnConflit]]:
    """Le filet du moteur : le réel où les heures des jours en conflit sont
    remises à 0, et ces jours.

    Même règle que la garde de génération (`jours_en_conflit`) : une heure saisie
    un jour d'arrêt ou d'absence non travaillée ne compte ni comme heure
    travaillée ni comme heure sup, et l'absence reste retenue ce jour-là, comme
    si les heures avaient été effacées du calendrier. Les entrées touchées sont
    des copies (`heures_ecartees` garde la valeur saisie) ; les autres sont
    rendues telles quelles.

    Les heures d'un mi-temps thérapeutique ne sont pas écartées : le moteur les
    paie (`payroll.engine.mi_temps_therapeutique`, TPT-b).
    """
    conflits = jours_en_conflit(calendrier_prevu, calendrier_reel, absences_validees)
    if not conflits:
        return list(calendrier_reel or []), []
    cles = {(c.annee, c.mois, c.jour) for c in conflits}
    reel: list[dict] = []
    for entree in calendrier_reel or []:
        if _cle(entree) in cles and _heures(entree.get("heures_faites")) != 0:
            entree = {
                **entree,
                "heures_faites": 0.0,
                "heures_ecartees": entree.get("heures_faites"),
            }
        reel.append(entree)
    return reel, conflits


def _heures_fr(heures: float) -> str:
    return f"{round(heures, 2):g}".replace(".", ",")


def message_heures_ecartees(conflits: Sequence[JourEnConflit]) -> str:
    """L'alerte du bulletin : les jours et les heures écartés, et quoi faire."""
    arrets = [c for c in conflits if est_un_arret(c.type_prevu)]
    absences = [c for c in conflits if not est_un_arret(c.type_prevu)]
    phrases = []
    if arrets:
        total = sum(c.heures_saisies for c in arrets)
        phrases.append(
            f"Heures saisies pendant l'arrêt, écartées du calcul : "
            f"{libelle_des_jours(arrets)} ({_heures_fr(total)} h)."
        )
    if absences:
        types = list(dict.fromkeys(libelle_absence(c.type_prevu) for c in absences))
        total = sum(c.heures_saisies for c in absences)
        phrases.append(
            f"Heures saisies pendant une absence ({', '.join(types)}), écartées du "
            f"calcul : {libelle_des_jours(absences)} ({_heures_fr(total)} h)."
        )
    if not phrases:
        return ""
    quoi = "l'arrêt ou l'absence" if arrets and absences else ("l'arrêt" if arrets else "l'absence")
    phrases.append(
        f"Effacez-les du calendrier, ou corrigez {quoi} si elles ont été travaillées."
    )
    return " ".join(phrases)


# --- Le message du refus ---


def _libelle_jour(jour: int) -> str:
    return "1er" if jour == 1 else str(jour)


def _enumerer(elements: Sequence[str]) -> str:
    if len(elements) <= 1:
        return "".join(elements)
    return f"{', '.join(elements[:-1])} et {elements[-1]}"


def libelle_des_dates(dates: Iterable[tuple[int, int, int]]) -> str:
    """« le 31 août et les 1er et 2 septembre » pour des (année, mois, jour)."""
    par_mois: dict[tuple[int, int], list[int]] = {}
    for annee, mois, jour in sorted(set(dates)):
        par_mois.setdefault((annee, mois), []).append(jour)
    groupes = []
    for (_, mois), jours in par_mois.items():
        nom_mois = _MOIS[mois - 1] if 1 <= mois <= 12 else ""
        article = "le" if len(jours) == 1 else "les"
        texte = f"{article} {_enumerer([_libelle_jour(j) for j in jours])} {nom_mois}"
        groupes.append(texte.strip())
    return _enumerer(groupes)


def libelle_des_jours(conflits: Sequence[JourEnConflit]) -> str:
    """Les jours en conflit, chaque mois nommé."""
    return libelle_des_dates((c.annee or 0, c.mois or 0, c.jour) for c in conflits)


def libelle_absence(type_jour: str) -> str:
    return _LIBELLES.get(type_jour) or type_jour.replace("_", " ")


def message_de_refus(prenom: str, conflits: Sequence[JourEnConflit]) -> str:
    """La phrase du refus de génération : qui, quoi, quels jours."""
    arrets = [c for c in conflits if est_un_arret(c.type_prevu)]
    absences = [c for c in conflits if not est_un_arret(c.type_prevu)]
    phrases = []
    if arrets:
        phrases.append(
            f"{prenom} est en arrêt, mais des heures sont saisies "
            f"{libelle_des_jours(arrets)}."
        )
    if absences:
        types = list(dict.fromkeys(libelle_absence(c.type_prevu) for c in absences))
        phrases.append(
            f"{prenom} a une absence ({', '.join(types)}), mais des heures sont "
            f"saisies {libelle_des_jours(absences)}."
        )
    return " ".join(phrases)


__all__ = [
    "CODE_ALERTE_MI_TEMPS_THERAPEUTIQUE",
    "JourEnConflit",
    "TYPE_MI_TEMPS_THERAPEUTIQUE",
    "alerte_mi_temps_therapeutique",
    "alerte_arret_sans_demande",
    "TYPES_ABSENCE_NON_TRAVAILLEE",
    "TYPES_NON_OUVRES_D_UN_ARRET",
    "arrets_necessaires",
    "derniere_entree_par_jour",
    "ecarter_heures_en_conflit",
    "est_absence_non_travaillee",
    "est_un_arret",
    "jours_de_mi_temps_therapeutique",
    "jours_en_conflit",
    "jours_sans_heures",
    "libelle_absence",
    "libelle_des_dates",
    "libelle_des_jours",
    "message_de_refus",
    "message_heures_ecartees",
]


# --- Arrêts qui se recouvrent avec une subrogation différente ---


def _plages(dates: Sequence[date]) -> list[tuple[date, date]]:
    plages: list[tuple[date, date]] = []
    for jour in sorted(dates):
        if plages and (jour - plages[-1][1]).days == 1:
            plages[-1] = (plages[-1][0], jour)
        else:
            plages.append((jour, jour))
    return plages


def _libelle_plage(debut: date, fin: date) -> str:
    nom_fin = _MOIS[fin.month - 1]
    if debut == fin:
        return f"le {_libelle_jour(debut.day)} {nom_fin}"
    nom_debut = "" if debut.month == fin.month else f" {_MOIS[debut.month - 1]}"
    return f"du {_libelle_jour(debut.day)}{nom_debut} au {_libelle_jour(fin.day)} {nom_fin}"


def alerte_arrets_contradictoires(
    absences_validees: Iterable[Mapping[str, Any]] | None, debut: date, fin: date
) -> dict[str, Any] | None:
    """Alerte du bulletin quand deux arrêts validés couvrent un même jour de la
    période, l'un subrogé, l'autre non. La saisie n'est pas bloquée (une
    prolongation recouvre souvent le dernier jour du premier arrêt) ; le
    bulletin suit le planning, c'est-à-dire le dernier arrêt validé.
    """
    subrogations: dict[date, set[bool]] = {}
    for absence in absences_validees or []:
        if not est_un_arret(str(absence.get("type") or "")):
            continue
        if str(absence.get("status") or _STATUT_VALIDE) != _STATUT_VALIDE:
            continue
        subrogee = bool(absence.get("subrogation_active"))
        for brut in absence.get("selected_days") or []:
            try:
                jour = date.fromisoformat(str(brut)[:10])
            except ValueError:
                continue
            if debut <= jour <= fin:
                subrogations.setdefault(jour, set()).add(subrogee)
    jours = sorted(j for j, valeurs in subrogations.items() if len(valeurs) > 1)
    if not jours:
        return None
    quand = _enumerer([_libelle_plage(a, b) for a, b in _plages(jours)])
    return {
        "code": "arrets_subrogation_contradictoire",
        "severity": "warning",
        "critique": False,
        "jours": [{"annee": j.year, "mois": j.month, "jour": j.day} for j in jours],
        "message": (
            f"Deux arrêts validés se recouvrent {quand}, l'un avec subrogation, l'autre sans. "
            "Le bulletin suit le planning : vérifiez dans Congés & absences quel arrêt est "
            "juste et corrigez l'autre."
        ),
    }


# --- « Arrêt maladie » posé au calendrier sans demande d'arrêt ---


def _date_du_jour(entree: Mapping[str, Any]) -> date | None:
    try:
        return date(int(entree["annee"]), int(entree["mois"]), int(entree["jour"]))
    except (KeyError, TypeError, ValueError):
        return None


def alerte_arret_sans_demande(
    calendrier_prevu: Iterable[Mapping[str, Any]] | None,
    absences_validees: Iterable[Mapping[str, Any]] | None,
    debut: date,
    fin: date,
) -> dict[str, Any] | None:
    """Alerte du bulletin quand un arrêt est posé au calendrier sans demande.

    Le type d'arrêt d'un jour n'est posé que par la validation d'une demande
    d'arrêt : un jour typé « Arrêt maladie » à la main n'en a pas. Le moteur le
    retient comme un arrêt (jour ouvré, ou jour de repos qui porte des heures)
    mais sans maintien, carence payée ni IJSS, et l'arrêt n'existe pas pour
    la DSN. On le dit, sans créer la demande à la place
    de la gestionnaire. Un jour couvert par une demande validée n'est pas
    concerné ; une demande validée sans type d'arrêt l'est (code
    `arret_sans_type`) : ses jours n'ont pas de type non plus.
    """
    couverts: set[date] = set()
    # Couverts par une demande validée qui n'a pas de type d'arrêt : le jour
    # n'en reçoit pas non plus, et le maintien l'écarte (17/11 : deux arrêts de
    # paternité repris sans type). Avant, ce cas n'était dit nulle part.
    sans_nature: set[date] = set()
    for absence in absences_validees or []:
        if not est_un_arret(str(absence.get("type") or "")):
            continue
        if str(absence.get("status") or _STATUT_VALIDE) != _STATUT_VALIDE:
            continue
        for brut in absence.get("selected_days") or []:
            try:
                jour_couvert = date.fromisoformat(str(brut)[:10])
            except ValueError:
                continue
            couverts.add(jour_couvert)
            if not absence.get("arret_type"):
                sans_nature.add(jour_couvert)
    jours: set[date] = set()
    jours_sans_nature: set[date] = set()
    for entree in calendrier_prevu or []:
        if not est_un_arret(str(entree.get("type") or "")) or entree.get("arret_type"):
            continue
        jour = _date_du_jour(entree)
        if jour is None or not (debut <= jour <= fin):
            continue
        heures = float(entree.get("heures_prevues") or entree.get("heures") or 0)
        if jour.weekday() >= 5 and not heures:
            continue
        if jour in sans_nature:
            jours_sans_nature.add(jour)
        elif jour not in couverts:
            jours.add(jour)
    if not jours and not jours_sans_nature:
        return None
    phrases = []
    if jours:
        tries = sorted(jours)
        quand = libelle_des_dates((j.year, j.month, j.day) for j in tries)
        retenue = (
            "cette journée est retenue" if len(tries) == 1 else "ces journées sont retenues"
        )
        phrases.append(
            f"Arrêt maladie posé au calendrier sans demande d'arrêt {quand} : "
            f"{retenue} sans maintien de salaire ni IJSS, et l'arrêt manque à "
            "la DSN. Enregistrez l'arrêt dans Congés & "
            "absences (« + Enregistrer un arrêt », avec son type d'arrêt), puis "
            "recalculez ce bulletin."
        )
    if jours_sans_nature:
        tries = sorted(jours_sans_nature)
        quand = libelle_des_dates((j.year, j.month, j.day) for j in tries)
        retenue = (
            "cette journée est retenue" if len(tries) == 1 else "ces journées sont retenues"
        )
        phrases.append(
            f"Arrêt enregistré sans type d'arrêt {quand} : {retenue} sans maintien "
            "de salaire ni IJSS. Indiquez le type de l'arrêt dans Congés & absences, "
            "puis recalculez ce bulletin."
        )
    tous = sorted(jours | jours_sans_nature)
    return {
        "code": "arret_sans_demande" if jours else "arret_sans_type",
        "severity": "warning",
        "critique": False,
        "jours": [{"annee": j.year, "mois": j.month, "jour": j.day} for j in tous],
        "message": " ".join(phrases),
    }



# --- Mi-temps thérapeutique : bulletin calculé, pas encore juste ---


def alerte_mi_temps_therapeutique(
    calendrier_prevu: Iterable[Mapping[str, Any]] | None,
    absences_validees: Iterable[Mapping[str, Any]] | None,
    debut: date,
    fin: date,
    jours_ecartes: Sequence[JourEnConflit] = (),
    *,
    forfait: bool = False,
) -> dict[str, Any] | None:
    """L'alerte critique du bulletin dont la période couvre un mi-temps
    thérapeutique, ou None.

    Plus posée depuis TPT-b (`payroll.engine.mi_temps_therapeutique` paie le
    temps travaillé) : elle reste pour les bulletins calculés avant, que la
    validation refuse tant qu'ils ne sont pas recalculés (même code).

    Le bulletin se génère (la garde ne refuse plus ces jours), mais Martine ne
    paie pas encore le temps travaillé pendant le mi-temps : aux heures, les
    heures saisies sont écartées du calcul ; au forfait jours, chaque jour
    compte comme un arrêt complet. Le bulletin est faux : l'alerte est
    critique (`critique`), elle l'écarte de « Valider les bulletins prêts » et
    la validation la refuse (`payslips.domain.coherence`).

    Les jours viennent du planning (type d'arrêt posé par la validation) et des
    demandes validées ; `jours_ecartes` (le filet du moteur) donne les heures.
    """
    prevu = [dict(e) for e in calendrier_prevu or [] if isinstance(e, Mapping)]
    absences = [dict(a) for a in absences_validees or [] if isinstance(a, Mapping)]
    par_jour = derniere_entree_par_jour(prevu)
    jours: set[date] = set()
    for cle in jours_de_mi_temps_therapeutique(prevu, absences):
        annee, mois, jour = cle
        try:
            d = date(int(annee), int(mois), int(jour))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        entree = par_jour.get(cle) or {}
        if est_un_arret(str(entree.get("type") or "")) and debut <= d <= fin:
            jours.add(d)
    for annee, mois, jour in _jours_de_mi_temps_valides(absences):
        try:
            d = date(annee, mois, jour)
        except ValueError:
            continue
        if debut <= d <= fin and d.weekday() < 5:
            jours.add(d)
    if not jours:
        return None
    premier, dernier = min(jours), max(jours)
    quand = _libelle_plage(premier, dernier)
    if forfait:
        quoi = (
            "temps travaillé pas encore payé par Martine (chaque jour compte comme "
            "un arrêt complet)"
        )
    else:
        heures = round(
            sum(
                c.heures_saisies
                for c in jours_ecartes
                if c.mi_temps_therapeutique
                and c.annee is not None
                and c.mois is not None
                and debut <= date(c.annee, c.mois, c.jour) <= fin
            ),
            2,
        )
        quoi = "heures travaillées pas encore payées par Martine" + (
            f" ({_heures_fr(heures)} h saisies, écartées du calcul)" if heures > 0 else ""
        )
    return {
        "code": CODE_ALERTE_MI_TEMPS_THERAPEUTIQUE,
        "severity": "warning",
        "critique": True,
        "jours": [{"annee": j.year, "mois": j.month, "jour": j.day} for j in sorted(jours)],
        "message": (
            f"Mi-temps thérapeutique {quand} : {quoi}. Bulletin à ne pas valider."
        ),
    }
