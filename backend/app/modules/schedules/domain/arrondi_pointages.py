"""Arrondi des arrivées et des départs d'un relevé importé (IMP-ARR, domaine pur).

Demande de la cliente du 03/12/2026, pour Mont Blanc Composite et Comitech
Composite : le calendrier garde l'arrivée et le départ pointés ; les heures du
jour se comptent entre l'arrivée et le départ arrondis, moins la pause de la
société ce jour-là. Réglage par société, `companies.settings.arrondi_pointages` ;
absent, rien ne change.

L'arrivée va à un début de poste :
- à moins de 20 min avant un début, à ce début (6 h 41 → 7 h, 5 h 20 → 5 h 30) ;
- sinon, en retard sur le début précédent et comptée depuis lui, jusqu'à 40 min
  après lui (6 h 05 et 6 h 40 → 6 h, la limite donnée par la cliente) ;
- sinon, en avance de moins d'une heure, au début suivant (équipe de 12 h :
  11 h 20 → 12 h, jamais « en retard de 3 h 20 sur le poste de 8 h ») ;
- sinon, aucun début connu n'explique l'arrivée : les heures du relevé restent.

Le début prévu au planning l'emporte quand l'arrivée est à sa portée (moins
d'une heure avant, 40 min au plus après). Hors de portée, il ne dit rien de la
journée : en octobre 2026, le planning de Mont Blanc dit 8 h pour tout le monde,
alors que les équipes commencent à 4 h, 6 h, 8 h et 12 h.

Le départ : avant la fin attendue du poste (début arrondi + heures prévues +
pause), l'heure pointée reste ; après, elle descend au pas de la société (15 min
par défaut), jamais sous la fin attendue (12 h 10 → 12 h). À 2 minutes près, un
départ compte pour l'heure pile ou la fin attendue qui le suit : badger à 11 h 59,
c'est partir à 12 h (« ils pointent à l'heure, 12 h pétante », réponse de la
cliente du 03/12 ; 11 h 59 descendait à 11 h 45, retour du 08/12 sur Comitech).
12 h 14 reste 12 h : la tolérance ne vaut que pour l'heure pile.

La pause de la société REMPLACE celle du relevé, dont le total déduit déjà les
sorties badgées : elle n'est retirée qu'une fois. Deux limites :
- une présence de 6 h ou moins ne perd pas de pause (C. trav. L3121-16 : la pause
  est due à partir de 6 h de travail ; un temps partiel de 4 h n'en prend pas) ;
- une sortie badgée d'une heure de plus que la pause n'en est pas une : les
  heures du relevé restent, et c'est dit.

Un badge oublié dans la journée (nombre impair) : le relevé apparie alors de
travers et son total est faux. Si l'arrivée est à un début de poste et le dernier
badge à la fin attendue (un quart d'heure près), ce badge est la sortie : la
journée se compte comme les autres (retour d'Elsa du 08/12/2026, 46 jours de
Mont Blanc). Sinon la sortie reste inconnue et les heures du relevé restent.

Arrivée en avance comptée (`avance_en_heures_sup`, réponse d'Elsa du 26/12 pour
Comitech : « 5 h 30 pour 6 h 30 : ce sera heure sup ») : une arrivée de 20 min à
2 h avant un début compte depuis l'arrivée, montée au pas de la société
(5 h 30 → 5 h 30, 6 h 24 → 6 h 30 au quart d'heure). Le début du poste reste celui
du jour (`debut` : paniers, retard, fin attendue) ; `debut_compte` et `avance`
disent d'où les heures se comptent. Les rattrapages de récupération se corrigent
à la main. Absent ou faux : l'arrivée va au début, comme avant.

Retard : plus de `seuil_retard` minutes (4) après le début retenu. Il est gardé
sur le jour et affiché ; les heures, elles, comptent depuis le début du poste :
la retenue du temps manqué reste à la main de la gestionnaire (jamais plus que
le temps manqué, C. trav. L1331-2).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.modules.schedules.domain.horaires_pointes import TYPES_AVEC_HORAIRE, en_minutes

logger = logging.getLogger(__name__)

#: Clé du réglage dans `companies.settings`, et de la note d'un jour du réel.
CLE_ARRONDI = "arrondi_pointages"
CLE_JOUR = "arrondi"

JOURS_SEMAINE = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")

#: À moins de tant de minutes avant un début : ce début.
AVANCE_COURTE = 20
#: Au plus tant de minutes après un début : en retard sur lui (« 6 h 40 »).
RETARD_MAX = 40
#: À moins de tant de minutes avant un début, faute de plus proche : ce début.
AVANCE_MAX = 60
#: Avance la plus longue comptée en heures sup (`avance_en_heures_sup`) ; au-delà,
#: aucun début n'explique l'arrivée et les heures du relevé restent.
AVANCE_MAX_EN_HEURES_SUP = 120
#: Présence (minutes) au-delà de laquelle la pause est retirée.
PRESENCE_SANS_PAUSE = 6 * 60
#: Badge oublié : le dernier badge est la sortie s'il tombe au plus tôt tant de
#: minutes avant la fin attendue, et si la journée tient dans l'amplitude légale
#: (13 h : C. trav. L3131-1).
TOLERANCE_SORTIE = 15
AMPLITUDE_MAX = 13 * 60
#: Départ badgé tant de minutes au plus avant l'heure pile (ou la fin attendue) : elle.
TOLERANCE_DEPART = 2
#: Sortie badgée au-delà de la pause (minutes) qui n'est plus une pause.
SORTIE_EN_PLUS_DE_LA_PAUSE = 60

SEUIL_RETARD_DEFAUT = 4
PAS_DEPART_DEFAUT = 15
PAS_DEPART = (15, 30, 60)
SEUIL_RETARD_MAX = 60
PAUSE_MAX = 180

#: Pourquoi les heures du relevé sont restées.
MOTIF_SANS_HORAIRE = "sans_horaire"
MOTIF_ARRIVEE_MANQUANTE = "arrivee_manquante"
MOTIF_DEPART_MANQUANT = "depart_manquant"
MOTIF_HORS_DEBUTS = "hors_debuts"
MOTIF_SORTIE_EN_JOURNEE = "sortie_en_journee"

_JOURNEE = 24 * 60
_HEURE = re.compile(r"^(\d{1,2})(?:[:h](\d{2})?)?$")


# ----- Le réglage -----


@dataclass(frozen=True)
class ReglageArrondi:
    """Minutes depuis minuit partout ; jours de semaine : 0 = lundi."""

    debuts: tuple[int, ...]
    debuts_par_jour: Mapping[int, tuple[int, ...]] = field(default_factory=dict)
    postes: tuple[int, ...] = ()
    pauses: Mapping[int, int] = field(default_factory=dict)
    seuil_retard: int = SEUIL_RETARD_DEFAUT
    pas_depart: int = PAS_DEPART_DEFAUT
    avance_en_heures_sup: bool = False

    def debuts_du(self, jour_semaine: int) -> tuple[int, ...]:
        """Les débuts possibles de ce jour : sa liste s'il en a une, sinon celle
        de la société ; les postes réglés au pointage s'y ajoutent toujours."""
        liste = self.debuts_par_jour.get(jour_semaine) or self.debuts
        return tuple(sorted({*liste, *self.postes}))

    def pause_du(self, jour_semaine: int) -> int:
        return int(self.pauses.get(jour_semaine) or 0)


def _lire_heure(valeur: Any) -> int | None:
    """« 06:00 », « 6h30 », « 6h », « 6 » → minutes ; illisible → None."""
    trouve = _HEURE.match(str(valeur).strip().lower().replace(" ", ""))
    if not trouve:
        return None
    h, mn = int(trouve.group(1)), int(trouve.group(2) or 0)
    return h * 60 + mn if h <= 23 and mn <= 59 else None


def _hhmm(minutes: int) -> str:
    minutes %= _JOURNEE
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _liste_d_heures(valeurs: Any) -> list[str]:
    if not isinstance(valeurs, (list, tuple)):
        raise ValueError("Les heures de début sont une liste, par exemple 04:00, 06:00, 07:00.")
    minutes: set[int] = set()
    for valeur in valeurs:
        lue = _lire_heure(valeur)
        if lue is None:
            raise ValueError(f"Heure de début illisible : {valeur}. Tapez par exemple 06:00 ou 6h30.")
        minutes.add(lue)
    return [_hhmm(m) for m in sorted(minutes)]


def _entier(valeur: Any, mini: int, maxi: int, message: str) -> int:
    if isinstance(valeur, bool):
        raise ValueError(message)
    try:
        nombre = float(valeur)
    except (TypeError, ValueError):
        raise ValueError(message) from None
    if not nombre.is_integer() or not mini <= nombre <= maxi:
        raise ValueError(message)
    return int(nombre)


def _par_jour(valeur: Any) -> dict[str, Any]:
    if valeur is None:
        return {}
    if not isinstance(valeur, Mapping):
        raise ValueError("Le réglage par jour de semaine se donne jour par jour (lundi, mardi…).")
    for jour in valeur:
        if jour not in JOURS_SEMAINE:
            raise ValueError(f"Jour de semaine inconnu : {jour}.")
    return dict(valeur)


def valider_arrondi_pointages(valeur: Any) -> dict[str, Any] | None:
    """Le réglage tel qu'il se range ; None le retire. ValueError dit quoi corriger."""
    if valeur is None:
        return None
    if not isinstance(valeur, Mapping):
        raise ValueError("Le réglage de l'arrondi des pointages est illisible.")
    debuts = _liste_d_heures(valeur.get("debuts") or [])
    debuts_par_jour = {
        jour: lus
        for jour, heures in _par_jour(valeur.get("debuts_par_jour")).items()
        if (lus := _liste_d_heures(heures or []))
    }
    actif = bool(valeur.get("actif"))
    if actif and not debuts:
        raise ValueError("Donnez au moins une heure de début possible, par exemple 06:00.")
    message_pause = f"La pause d'un jour est un nombre de minutes, de 0 à {PAUSE_MAX}."
    pauses = {
        jour: minutes
        for jour, brut in _par_jour(valeur.get("pauses")).items()
        if (minutes := _entier(0 if brut in (None, "") else brut, 0, PAUSE_MAX, message_pause))
    }
    seuil = valeur.get("seuil_retard")
    pas = valeur.get("pas_depart")
    message_pas = "Le départ s'arrondit à 15, 30 ou 60 minutes."
    pas_lu = PAS_DEPART_DEFAUT if pas is None else _entier(pas, 15, 60, message_pas)
    if pas_lu not in PAS_DEPART:
        raise ValueError(message_pas)
    return {
        "actif": actif,
        "debuts": debuts,
        "debuts_par_jour": debuts_par_jour,
        "pauses": pauses,
        "seuil_retard": SEUIL_RETARD_DEFAUT
        if seuil is None
        else _entier(
            seuil, 0, SEUIL_RETARD_MAX, f"Le seuil de retard est un nombre de minutes, de 0 à {SEUIL_RETARD_MAX}."
        ),
        "pas_depart": pas_lu,
        **({"avance_en_heures_sup": True} if valeur.get("avance_en_heures_sup") is True else {}),
    }


def reglage_arrondi(
    settings: Mapping[str, Any] | None, postes: Iterable[int] = ()
) -> ReglageArrondi | None:
    """Le réglage actif de `companies.settings`, ou None (rien ne change).

    `postes` : les entrées des postes réglés au pointage de la société
    (`company_punch_shift_slots`), en minutes ; ils s'ajoutent aux débuts."""
    brut = settings.get(CLE_ARRONDI) if isinstance(settings, Mapping) else None
    if not isinstance(brut, Mapping) or not brut.get("actif"):
        return None
    try:
        valeur = valider_arrondi_pointages(brut)
    except ValueError as exc:
        logger.warning("Arrondi des pointages : réglage ignoré — %s", exc)
        return None
    if valeur is None:
        return None
    return ReglageArrondi(
        debuts=tuple(_lire_heure(h) or 0 for h in valeur["debuts"]),
        debuts_par_jour={
            JOURS_SEMAINE.index(jour): tuple(_lire_heure(h) or 0 for h in heures)
            for jour, heures in valeur["debuts_par_jour"].items()
        },
        postes=tuple(int(p) for p in postes),
        pauses={JOURS_SEMAINE.index(jour): minutes for jour, minutes in valeur["pauses"].items()},
        seuil_retard=valeur["seuil_retard"],
        pas_depart=valeur["pas_depart"],
        avance_en_heures_sup=bool(valeur.get("avance_en_heures_sup")),
    )


# ----- La règle -----


def debut_retenu(
    arrivee: int, debuts: Iterable[int], debut_prevu: int | None = None
) -> int | None:
    """Le début de poste d'une arrivée, en minutes ; None : aucun ne l'explique."""
    if debut_prevu is not None and -AVANCE_MAX < arrivee - debut_prevu <= RETARD_MAX:
        return debut_prevu
    tries = sorted(debuts)
    suivant = next((d for d in tries if d >= arrivee), None)
    precedent = next((d for d in reversed(tries) if d <= arrivee), None)
    if suivant is not None and suivant - arrivee < AVANCE_COURTE:
        return suivant
    if precedent is not None and arrivee - precedent <= RETARD_MAX:
        return precedent
    if suivant is not None and suivant - arrivee < AVANCE_MAX:
        return suivant
    return None


def debut_d_une_longue_avance(
    arrivee: int, debuts: Iterable[int], debut_prevu: int | None = None
) -> int | None:
    """Avec `avance_en_heures_sup`, le début d'une arrivée de plus d'une heure
    et jusqu'à 2 h avant lui (« 5 h 30 pour 6 h 30 » ; semaine 44 de Comitech :
    vers 5 h 40 pour 7 h). Le début prévu au planning, s'il y en a un, est le
    seul candidat. Jamais quand un début la précède de moins de 2 h : l'arrivée
    peut être un retard sur lui (début 5 h, arrivée 5 h 50), le relevé reste."""
    candidats = [debut_prevu] if debut_prevu is not None else sorted(debuts)
    if any(0 <= arrivee - d <= AVANCE_MAX_EN_HEURES_SUP for d in candidats):
        return None
    return next((d for d in candidats if 0 < d - arrivee <= AVANCE_MAX_EN_HEURES_SUP), None)


def depart_arrondi(depart: int, fin_attendue: int, pas: int) -> int:
    """Avant la fin attendue : l'heure pointée ; après : le pas inférieur, jamais
    sous la fin attendue. À `TOLERANCE_DEPART` minutes près, la fin attendue ou
    l'heure pile qui suit (11 h 59 → 12 h, jamais 11 h 45)."""
    if depart <= fin_attendue:
        return fin_attendue if fin_attendue - depart <= TOLERANCE_DEPART else depart
    heure_pile = -(-depart // 60) * 60
    if heure_pile - depart <= TOLERANCE_DEPART:
        return heure_pile
    return max(fin_attendue, depart // pas * pas)


def _releve_garde(motif: str, heures: float, **en_plus: Any) -> dict[str, Any]:
    return {"motif": motif, "releve": heures, "heures": heures, "retard": 0, **en_plus}


def _retard_d_une_arrivee(
    reglage: ReglageArrondi, jour: date, arrivee: int, debut_prevu: Any
) -> dict[str, Any]:
    """Sans sortie lisible, les heures du relevé restent, mais l'arrivée dit déjà
    le début du poste et le retard (S6 : M.D., Mont Blanc, 23/09, arrivée 4 h 05,
    retard perdu). Rien quand aucun début ne l'explique."""
    semaine = jour.weekday()
    prevu = en_minutes(debut_prevu)
    retenu = debut_retenu(arrivee, reglage.debuts_du(semaine), prevu)
    if retenu is None and reglage.avance_en_heures_sup:
        retenu = debut_d_une_longue_avance(arrivee, reglage.debuts_du(semaine), prevu)
    if retenu is None:
        return {}
    minutes = arrivee - retenu
    return {"debut": _hhmm(retenu), "retard": minutes if minutes > reglage.seuil_retard else 0}


def arrondir_le_jour(
    reglage: ReglageArrondi,
    *,
    jour: date,
    debut: Any,
    fin: Any,
    heures_releve: float,
    heures_prevues: float | None,
    debut_prevu: Any = None,
    dernier_badge: Any = None,
) -> dict[str, Any]:
    """Ce que le calendrier garde d'un jour de relevé (clé `arrondi`).

    `heures` : les heures du jour ; `releve` : le total lu ; `retard` : minutes de
    retard au-delà du seuil (0 sinon) ; `debut`, `fin`, `pause` : arrondis. Quand
    le relevé reste, `motif` dit pourquoi. `badge_oublie` : la sortie est le
    dernier badge d'un jour où il en manque un (`dernier_badge`)."""
    releve = round(float(heures_releve), 2)
    arrivee, depart = en_minutes(debut), en_minutes(fin)
    if arrivee is None and depart is None:
        return _releve_garde(MOTIF_SANS_HORAIRE, releve)
    if arrivee is None:
        return _releve_garde(MOTIF_ARRIVEE_MANQUANTE, releve)
    badge_oublie = depart is None
    if badge_oublie:
        depart = en_minutes(dernier_badge)
    if depart is None:
        return _releve_garde(
            MOTIF_DEPART_MANQUANT,
            releve,
            **_retard_d_une_arrivee(reglage, jour, arrivee, debut_prevu),
        )
    if depart <= arrivee:
        depart += _JOURNEE

    semaine = jour.weekday()
    prevu = en_minutes(debut_prevu)
    retenu = debut_retenu(arrivee, reglage.debuts_du(semaine), prevu)
    if retenu is None and reglage.avance_en_heures_sup:
        retenu = debut_d_une_longue_avance(arrivee, reglage.debuts_du(semaine), prevu)
    if retenu is None or (depart <= retenu and not badge_oublie):
        return _releve_garde(MOTIF_HORS_DEBUTS, releve)

    debut_compte = retenu
    if reglage.avance_en_heures_sup and retenu - arrivee >= AVANCE_COURTE:
        # Montée au pas : 6 h 24 → 6 h 30 au quart d'heure, jamais après le début.
        debut_compte = min(retenu, -(-arrivee // reglage.pas_depart) * reglage.pas_depart)
    minutes_de_retard = arrivee - retenu
    retard = minutes_de_retard if minutes_de_retard > reglage.seuil_retard else 0
    pause_du_jour = reglage.pause_du(semaine)
    sorties_badgees = 0 if badge_oublie else (depart - arrivee) - releve * 60
    if sorties_badgees > pause_du_jour + SORTIE_EN_PLUS_DE_LA_PAUSE:
        return _releve_garde(
            MOTIF_SORTIE_EN_JOURNEE, releve, debut=_hhmm(retenu), retard=retard
        )

    # La pause et la fin attendue restent celles du poste : l'avance ne change
    # que le début compté (sinon un badge de sortie oublié d'un poste court
    # reculait la fin attendue et faisait garder le relevé).
    pause = pause_du_jour if depart - retenu > PRESENCE_SANS_PAUSE else 0
    fin_attendue = retenu + round(float(heures_prevues or 0.0) * 60) + pause
    if badge_oublie and not (
        heures_prevues
        and depart >= fin_attendue - TOLERANCE_SORTIE
        and depart - retenu <= AMPLITUDE_MAX
    ):
        return _releve_garde(MOTIF_DEPART_MANQUANT, releve, debut=_hhmm(retenu), retard=retard)
    sortie = depart_arrondi(depart, fin_attendue, reglage.pas_depart)
    return {
        "debut": _hhmm(retenu),
        "fin": _hhmm(sortie),
        "pause": pause,
        "releve": releve,
        "heures": round(max(0, sortie - debut_compte - pause) / 60.0, 2),
        "retard": retard,
        **(
            {"debut_compte": _hhmm(debut_compte), "avance": retenu - debut_compte}
            if debut_compte < retenu
            else {}
        ),
        **({"badge_oublie": True} if badge_oublie else {}),
    }


# ----- La note d'un jour du calendrier -----


def note_du_jour(entree: Mapping[str, Any] | None) -> Mapping[str, Any]:
    """La note d'arrondi d'un jour du réel (vide sans elle)."""
    note = (entree or {}).get(CLE_JOUR)
    return note if isinstance(note, Mapping) else {}


def en_retard(entree: Mapping[str, Any] | None) -> bool:
    """Le jour travaillé porte-t-il un retard, noté par l'arrondi ou à la main ?"""
    return bool(note_du_jour(entree).get("retard")) and jour_travaille(entree)


def debut_du_poste(entree: Mapping[str, Any] | None) -> Any:
    """Le début de poste d'un jour : l'arrivée arrondie, sinon celle pointée."""
    return note_du_jour(entree).get("debut") or (entree or {}).get("debut")


def jour_travaille(entree: Mapping[str, Any] | None) -> bool:
    """Un jour du réel qui porte des heures (samedi ou férié travaillé compris)."""
    entree = entree or {}
    try:
        heures = float(entree.get("heures_faites") or 0)
    except (TypeError, ValueError):
        return False
    return heures > 0 and str(entree.get("type") or "").strip().lower() in TYPES_AVEC_HORAIRE


def garder_les_arrondis(
    entrant: Iterable[Mapping[str, Any]], stocke: Iterable[Any] | None
) -> list[dict[str, Any]]:
    """Le calendrier réel enregistré à l'écran, avec les notes d'arrondi gardées.

    À passer après `garder_les_horaires` (arrivée et départ y sont définitifs). La
    note appartient au serveur : celle que l'écran renvoie est ignorée.

    - heures changées seules : la note reste, donc le retard aussi (retirer un
      quart d'heure à un salarié en retard ne lui rend pas sa prime) ;
    - arrivée changée ou effacée à la main : l'arrondi et le retard ne décrivent
      plus la journée, ils partent ;
    - `retard` envoyé (vrai ou faux) : la gestionnaire l'a marqué ou retiré ;
    - jour qui n'est plus travaillé : plus de note.

    Les deux changements à la main laissent `a_la_main`, qui protège le jour
    quand le même relevé est réimporté."""
    anciens = {e.get("jour"): e for e in stocke or [] if isinstance(e, Mapping)}
    out: list[dict[str, Any]] = []
    for entree in entrant:
        jour = dict(entree)
        jour.pop(CLE_JOUR, None)
        retard = jour.pop("retard", None)
        ancien = anciens.get(jour.get("jour"))
        note = dict(note_du_jour(ancien))
        if jour_travaille(jour):
            if note and (jour.get("debut") or None) != ((ancien or {}).get("debut") or None):
                note = {"a_la_main": True}
            elif note and jour.get("fin") and jour["fin"] != (ancien or {}).get("fin"):
                note = {k: v for k, v in note.items() if k != "fin"} | {"a_la_main": True}
            if retard is not None and bool(retard) != bool(note.get("retard")):
                note = {**note, "retard": bool(retard), "a_la_main": True}
            if note:
                jour[CLE_JOUR] = note
        out.append(jour)
    return out
