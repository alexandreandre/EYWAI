"""L'import DSN donne à Martine les cumuls du cabinet (E2, 30/11/2026).

Quand un import est validé pour une société sans bascule posée, Martine écrit
pour chaque salarié présent au dernier mois importé son solde d'ouverture
(`employee_schedules.cumuls` de ce mois, `ouverture_dsn.construire_l_ouverture`),
puis pose la bascule (`company_payroll_takeover`, source « dsn ») à ce mois :
les mois importés sont verrouillés, le premier mois calculé est le suivant et
il enchaîne sur les cumuls du cabinet.

Aucun bulletin n'est écrit pour les mois importés. Le générateur ne lit que
les cumuls du mois précédent (`employee_schedules.cumuls`) ; une DSN ne porte
ni lignes, ni net à payer, ni PDF : un « bulletin » bâti dessus s'afficherait
dans la liste de la paie et dans l'espace du salarié comme une fiche qu'il n'a
jamais reçue, et nourrirait le journal et les exports de lignes vides. C'est
aussi ce que fait la reprise Mont Blanc pour un mois connu par la seule DSN
(`scripts/reprise_mont_blanc.complements_depuis_la_dsn` : « ils entrent dans le
solde d'ouverture seulement ; aucun bulletin n'est écrit pour eux »).

Garde-fous : rien n'est réécrit pour une société qui a déjà une bascule, des
bulletins, ou des cumuls que cette reprise n'a pas écrits ; un import qui ne
couvre pas tous les mois de l'année jusqu'au dernier ne pose rien et le dit ;
réimporter le même fichier ne double rien (la bascule posée, plus rien ne
s'écrit ; avant elle, les mêmes valeurs s'écrivent à la même place).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from datetime import date, datetime
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

from app.core.database import get_supabase_admin_client
from app.core.logging import get_logger
from app.modules.dsn_import.domain.declarations import TYPES_ANNULE_ET_REMPLACE
from app.modules.dsn_import.application.ouverture_dsn import (
    SOURCE_REPRISE_DSN,
    Reglages,
    construire_l_ouverture,
    liste_en_clair,
    mois_en_clair,
    mois_manquants,
)

logger = get_logger("modules.dsn_import.reprise_des_cumuls")

#: États d'une reprise, pour l'écran et le rapport de validation.
A_POSER = "a_poser"
POSEE = "posee"
BASCULE_EXISTANTE = "bascule_existante"
BULLETINS_EXISTANTS = "bulletins_existants"
CUMULS_EXISTANTS = "cumuls_existants"
PARTIELLE = "partielle"
NON_DEMANDEE = "non_demandee"
APERCU_A_REFAIRE = "apercu_a_refaire"
ECHEC = "echec"
SANS_SALARIE = "sans_salarie"
DOUBLONS = "doublons"
SANS_FICHE = "sans_fiche"
SANS_SOCIETE = "sans_societe"

#: Les états où rien n'a été écrit parce que la société a déjà sa paie.
ETATS_INTOUCHES = (BASCULE_EXISTANTE, BULLETINS_EXISTANTS, CUMULS_EXISTANTS)


def _mm_aaaa(periode: str) -> str:
    return f"{periode[5:7]}/{periode[:4]}"


def _mois_suivant(periode: str) -> str:
    annee, mois = int(periode[:4]), int(periode[5:7])
    return f"{annee + (mois == 12):04d}-{mois % 12 + 1:02d}"


# --- Regroupement des cumuls du lot -------------------------------------------

#: Type de déclaration S20.G00.05.002 qui remplace une DSN déjà déposée : 03 et 05
#: (le 04 « annule » ne remplace rien ; il était compté ici jusqu'au 02/12). Le
#: dépôt ne garde déjà qu'une déclaration par mois (domain/declarations.py) : ce
#: tri ne sert plus qu'aux cumuls d'un lot plus ancien.
_CLES_SOMMEES = ("brut", "net_fiscal", "pas", "heures", "hs_heures", "hs_montant",
                 "net_hs_exonerees", "reduction_generale", "ppv")
_CLES_FACULTATIVES = ("smic_reduction", "base_02", "jours_plafond")


def _memes_montants(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    return all(a.get(c) == b.get(c) for c in (*_CLES_SOMMEES, *_CLES_FACULTATIVES))


def regrouper(
    cumul_items: Iterable[Mapping[str, Any]],
    resoudre: Callable[[str], str | None],
) -> dict[str, dict[str, Any]]:
    """Les cumuls du lot, par société.

    {clé de société: {"mois_par_siret": {siret: {mois}}, "salaries": {nir: {mois:
    totaux}}, "sirets_du_salarie": {nir: {siret}}, "references": {nir: [(siret,
    clé du salarié)]}, "doublons": {mois}, "complet"}}.

    `resoudre(siret)` rend la société (ou None, société pas encore créée : la clé
    est alors « siret:… »). `complet` est faux si un élément date d'avant la
    reprise des cumuls (aperçu à refaire). Un salarié déclaré deux fois le même
    mois dans le même établissement : la DSN « annule et remplace » l'emporte ;
    deux déclarations identiques n'en font qu'une ; sinon le mois est en
    `doublons` et la reprise ne se fait pas (rien n'est deviné)."""
    groupes: dict[str, dict[str, Any]] = {}
    par_etablissement: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for it in cumul_items:
        if it.get("item_type") not in (None, "cumul"):
            continue
        payload = it.get("mapped_payload") or {}
        siret = str(payload.get("siret") or "")
        periode = str(payload.get("period") or "")[:7]
        if not siret or len(periode) < 7:
            continue
        cle = resoudre(siret) or f"siret:{siret}"
        groupe = groupes.setdefault(
            cle,
            {"mois_par_siret": {}, "salaries": {}, "sirets_du_salarie": {}, "references": {},
             "doublons": set(), "complet": True},
        )
        groupe["mois_par_siret"].setdefault(siret, set()).add(periode)
        totaux = payload.get("totaux_reprise")
        if not isinstance(totaux, dict):
            groupe["complet"] = False
            continue
        cle_salarie = str(payload.get("employee_key") or payload.get("nir") or "")
        nir = str(payload.get("nir") or cle_salarie)
        if not nir:
            continue
        groupe["sirets_du_salarie"].setdefault(nir, set()).add(siret)
        references = groupe["references"].setdefault(nir, [])
        if (siret, cle_salarie) not in references:
            references.append((siret, cle_salarie))
        cle_mois = (cle, nir, siret, periode)
        deja = par_etablissement.get(cle_mois)
        if deja is None or _memes_montants(deja, totaux):
            par_etablissement[cle_mois] = dict(totaux)
            continue
        remplace = [t for t in (deja, totaux) if str(t.get("type_declaration") or "") in TYPES_ANNULE_ET_REMPLACE]
        if len(remplace) == 1:
            par_etablissement[cle_mois] = dict(remplace[0])
        else:
            groupe["doublons"].add(periode)
    for (cle, nir, _siret, periode), totaux in par_etablissement.items():
        salarie = groupes[cle]["salaries"].setdefault(nir, {})
        deja = salarie.get(periode)
        if deja is None:
            salarie[periode] = dict(totaux)
            continue
        # Le même salarié sur deux établissements de la société, le même mois.
        fusion = dict(deja)
        for cle_num in _CLES_SOMMEES:
            fusion[cle_num] = round(float(deja.get(cle_num) or 0) + float(totaux.get(cle_num) or 0), 2)
        for cle_opt in _CLES_FACULTATIVES:
            valeurs = [v for v in (deja.get(cle_opt), totaux.get(cle_opt)) if v is not None]
            fusion[cle_opt] = round(sum(float(v) for v in valeurs), 2) if valeurs else None
        salarie[periode] = fusion
    return groupes


def _mois_du_groupe(groupe: Mapping[str, Any]) -> set[str]:
    return set().union(*(groupe.get("mois_par_siret") or {}).values()) if groupe.get("mois_par_siret") else set()


def _bascule_du_groupe(groupe: Mapping[str, Any]) -> str | None:
    mois = sorted(_mois_du_groupe(groupe))
    return mois[-1] if mois else None


def _mois_du_salarie(groupe: Mapping[str, Any], nir: str) -> set[str]:
    """Les mois du lot pour les établissements où ce salarié est déclaré : un
    mois sans DSN de son établissement manque, même si un autre l'a."""
    par_siret = groupe.get("mois_par_siret") or {}
    sirets = (groupe.get("sirets_du_salarie") or {}).get(nir) or set()
    return set().union(*(par_siret.get(s, set()) for s in sirets)) if sirets else set()


def _presents_a_la_bascule(groupe: Mapping[str, Any], bascule: str) -> dict[str, dict[str, Any]]:
    return {
        nir: mois
        for nir, mois in (groupe.get("salaries") or {}).items()
        if bascule in mois
    }


def _manquants(groupe: Mapping[str, Any], bascule: str) -> list[str]:
    manquants: set[str] = set()
    for nir, mois in _presents_a_la_bascule(groupe, bascule).items():
        manquants.update(
            mois_manquants(bascule, [mois[bascule].get("debut_contrat")], _mois_du_salarie(groupe, nir))
        )
    return sorted(manquants)


def _sort_au_mois_de_bascule(totaux: Mapping[str, Any], bascule: str) -> bool:
    """Contrat terminé dans le mois de bascule : plus de paie après, pas
    d'ouverture nécessaire."""
    fin = str(totaux.get("fin_contrat") or "")
    return bool(fin) and fin[:7] <= bascule


def _blocage(groupe: Mapping[str, Any], bascule: str) -> tuple[str, str, dict[str, Any]] | None:
    """(état, phrase, détails) si le lot ne permet pas de reprendre les cumuls."""
    if not groupe.get("complet", True):
        return APERCU_A_REFAIRE, (
            "Cet aperçu date d'avant la reprise des cumuls : redéposez les mêmes "
            "fichiers pour que Martine reprenne les cumuls du cabinet."
        ), {}
    doublons = sorted(groupe.get("doublons") or [])
    if doublons:
        return DOUBLONS, (
            f"Deux DSN différentes pour {liste_en_clair(doublons)} : Martine ne sait pas "
            "laquelle compte et ne reprend pas les cumuls. Déposez une seule DSN par mois "
            "(la dernière envoyée)."
        ), {"mois_en_double": doublons}
    manquants = _manquants(groupe, bascule)
    if manquants:
        return PARTIELLE, _phrase_manquants(manquants, bascule), {"mois_manquants": manquants}
    if not _presents_a_la_bascule(groupe, bascule):
        return SANS_SALARIE, "Aucun salarié payé au dernier mois importé : aucun cumul à reprendre.", {}
    return None


# --- Garde-fous de la société --------------------------------------------------


def garde_de_la_societe(company_id: str, client: Any) -> tuple[str, str] | None:
    """(état, phrase) si la société a déjà sa paie dans Martine, sinon None.

    Lecture qui échoue : la garde ferme (rien ne s'écrit) et le dit."""
    try:
        bascule = (
            client.table("company_payroll_takeover")
            .select("cutoff_year, cutoff_month")
            .eq("company_id", company_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        if bascule:
            periode = f"{int(bascule[0]['cutoff_year']):04d}-{int(bascule[0]['cutoff_month']):02d}"
            return BASCULE_EXISTANTE, (
                f"La reprise de la paie de cette société est déjà posée au {_mm_aaaa(periode)} : "
                "cet import ne change ni ses cumuls ni sa date de reprise."
            )
        bulletins = (
            client.table("payslips").select("id").eq("company_id", company_id).limit(1).execute().data
            or []
        )
        if bulletins:
            return BULLETINS_EXISTANTS, (
                "Cette société a déjà des bulletins dans Martine : cet import ne reprend pas les "
                "cumuls du cabinet, ceux de Martine restent."
            )
        lignes = (
            client.table("employee_schedules")
            .select("cumuls")
            .eq("company_id", company_id)
            .not_.is_("cumuls", "null")
            .limit(500)
            .execute()
            .data
            or []
        )
        for ligne in lignes:
            cumuls = ligne.get("cumuls")
            if not isinstance(cumuls, dict) or not cumuls:
                continue
            if (cumuls.get("reprise") or {}).get("source") == SOURCE_REPRISE_DSN:
                continue
            return CUMULS_EXISTANTS, (
                "Des cumuls de paie existent déjà pour cette société dans Martine : cet import "
                "ne les remplace pas."
            )
    except Exception:  # une garde illisible ferme : rien ne s'écrit
        logger.exception("Garde de la reprise des cumuls illisible pour %s", company_id)
        return ECHEC, (
            "Martine n'a pas pu vérifier l'état de la paie de cette société : les cumuls du "
            "cabinet ne sont pas repris. Recommencez l'import plus tard."
        )
    return None


# --- Ce que l'aperçu annonce ---------------------------------------------------


def _phrase_manquants(manquants: list[str], bascule: str) -> str:
    premier = f"janvier {bascule[:4]}"
    return (
        f"Il manque les DSN de {liste_en_clair(manquants)} : Martine ne reprend pas les cumuls "
        f"du cabinet. Déposez ensemble toutes les DSN de {premier} à {mois_en_clair(bascule)}."
    )


def _phrase_d_ancien_mois(bascule: str, aujourd_hui: date) -> str:
    """Le dernier mois déposé est loin derrière : le dire avant de valider."""
    rang = int(bascule[:4]) * 12 + int(bascule[5:7])
    if rang >= aujourd_hui.year * 12 + aujourd_hui.month - 1:
        return ""
    return (
        f" Si l'ancien logiciel a payé les mois après {mois_en_clair(bascule)}, déposez-les "
        "dans le même envoi : une fois la reprise posée, ils ne pourront plus l'être."
    )


def projeter(
    cumul_items: Iterable[Mapping[str, Any]],
    sirets_resolus: Mapping[str, str | None],
    *,
    client: Any = None,
    aujourd_hui: date | None = None,
) -> list[dict[str, Any]]:
    """Ce que la validation fera des cumuls si la reprise est demandée, société par
    société, en une phrase."""
    client = client or get_supabase_admin_client()
    aujourd_hui = aujourd_hui or datetime.now(ZoneInfo("Europe/Paris")).date()
    groupes = regrouper(cumul_items, lambda siret: sirets_resolus.get(siret))
    projection: list[dict[str, Any]] = []
    for cle, groupe in groupes.items():
        company_id = None if cle.startswith("siret:") else cle
        bascule = _bascule_du_groupe(groupe)
        if not bascule:
            continue
        entree: dict[str, Any] = {
            "company_id": company_id,
            "sirets": sorted(groupe["mois_par_siret"]),
            "mois_de_bascule": bascule,
        }
        garde = garde_de_la_societe(company_id, client) if company_id else None
        blocage = None if garde else _blocage(groupe, bascule)
        if garde:
            entree.update(etat=garde[0], message=garde[1])
        elif blocage:
            entree.update(etat=blocage[0], message=blocage[1], **blocage[2])
        else:
            presents = _presents_a_la_bascule(groupe, bascule)
            suivant = _mois_suivant(bascule)
            entree.update(
                etat=A_POSER,
                salaries=len(presents),
                message=(
                    f"Si vous reprenez la paie de cette société, Martine reprend les cumuls du "
                    f"cabinet à fin {mois_en_clair(bascule)} pour {len(presents)} salarié(s) et "
                    f"la paie se calcule dans Martine dès {mois_en_clair(suivant)} ; les mois "
                    "déposés ne s'y calculeront plus."
                    + _phrase_d_ancien_mois(bascule, aujourd_hui)
                ),
            )
        projection.append(entree)
    return projection


# --- La reprise ----------------------------------------------------------------


def reglages_de_l_annee(company_id: str, annee: int, client: Any) -> Reglages:
    """SMIC horaire que la réduction générale retient (le calcul même du moteur),
    plafond de la sécurité sociale de l'année, début de la période des congés."""
    from app.modules.payroll.engine import legal_constants as lc

    smic: float | None = None
    try:
        from app.modules.payroll.engine.baremes_loader import (
            assembler_baremes,
            baremes_de_l_annee,
            charger_db_baremes,
        )
        from app.modules.payroll.engine.calcul_reduction_generale import (
            _smic_horaire_de_reference,
        )

        baremes = baremes_de_l_annee(assembler_baremes(charger_db_baremes(client)), annee)
        smic = _smic_horaire_de_reference(
            SimpleNamespace(baremes=baremes, year=annee, alertes_baremes=[])
        ) or None
    except Exception:  # sans SMIC, l'ouverture le dit
        logger.exception("SMIC de la réduction générale %s illisible", annee)
    debut = 6
    try:
        from app.modules.absences.infrastructure.leave_settings_repository import (
            get_leave_policy,
        )

        debut = int(get_leave_policy(company_id).cp_reference_period_start_month or 6)
    except Exception:  # noqa: BLE001 - réglage par défaut : juin
        logger.warning("Période des congés de %s illisible : juin", company_id)
    return Reglages(
        smic_horaire=smic,
        pss_mensuel=lc.PSS_MENSUEL_PAR_ANNEE.get(annee),
        debut_periode_conges=debut,
    )


def etat_sans_ecrire(company_id: str, groupe: Mapping[str, Any], client: Any = None) -> dict[str, Any] | None:
    """Ce qui empêche de reprendre les cumuls de cette société avec ce lot (rapport
    d'une ligne), ou None si la reprise peut se poser. Aucune écriture.

    Sert la reprise elle-même et le rapport d'une validation sans reprise : la
    phrase dit alors la vraie raison (mois manquants, société déjà payée…)."""
    rapport: dict[str, Any] = {"company_id": company_id}
    bascule = _bascule_du_groupe(groupe)
    if not bascule:
        return {**rapport, "etat": SANS_SALARIE, "message": "Aucun mois importé."}
    rapport["mois_de_bascule"] = bascule
    if not groupe.get("complet", True):
        etat, phrase, details = _blocage(groupe, bascule)
        return {**rapport, "etat": etat, "message": phrase, **details}
    garde = garde_de_la_societe(company_id, client or get_supabase_admin_client())
    if garde:
        return {**rapport, "etat": garde[0], "message": garde[1]}
    blocage = _blocage(groupe, bascule)
    if blocage:
        return {**rapport, "etat": blocage[0], "message": blocage[1], **blocage[2]}
    return None


def refuser_les_societes_deja_payees(
    company_ids: Iterable[str],
    nom_de: Callable[[str], str | None],
    client: Any = None,
) -> None:
    """Import par un RH : une société déjà payée dans Martine (bascule, bulletins,
    cumuls) déclare ses DSN depuis Martine ; en importer d'ailleurs mêlerait deux
    paies. Lève `ImportRefuse` avant toute écriture, avec la même garde que la
    reprise des cumuls. Une lecture impossible refuse aussi (la garde ferme)."""
    from app.modules.dsn_import.application.perimetre import ImportRefuse

    client = client or get_supabase_admin_client()
    for company_id in sorted({str(c) for c in company_ids if c}):
        garde = garde_de_la_societe(company_id, client)
        if not garde:
            continue
        nom = nom_de(company_id) or "Cette société"
        if garde[0] == ECHEC:
            raise ImportRefuse(
                f"Martine n'a pas pu vérifier si {nom} est déjà payée dans Martine : rien n'a "
                "été importé. Recommencez dans quelques minutes."
            )
        raise ImportRefuse(
            f"{nom} est déjà payée dans Martine : ses DSN partent de Martine. Rien n'a été importé."
        )


def poser_la_reprise(
    company_id: str,
    groupe: Mapping[str, Any],
    *,
    trouver_salarie: Callable[[str, str], Mapping[str, Any] | None],
    lot_id: str | None = None,
    user_id: str | None = None,
    client: Any = None,
    reglages: Reglages | None = None,
) -> dict[str, Any]:
    """Écrit les soldes d'ouverture puis la bascule d'une société ; rend le rapport.

    `trouver_salarie(company_id, nir)` : la fiche du salarié dans la société."""
    client = client or get_supabase_admin_client()
    empechement = etat_sans_ecrire(company_id, groupe, client)
    if empechement:
        return empechement
    bascule = str(_bascule_du_groupe(groupe))
    rapport: dict[str, Any] = {"company_id": company_id, "mois_de_bascule": bascule}
    presents = _presents_a_la_bascule(groupe, bascule)

    annee, mois = int(bascule[:4]), int(bascule[5:7])
    reglages = reglages or reglages_de_l_annee(company_id, annee, client)
    ouvertures: list[tuple[str, dict[str, Any]]] = []
    sans_fiche: list[str] = []
    partis: int = 0
    a_verifier: dict[str, list[str]] = {}
    for nir, mois_du_salarie in sorted(presents.items()):
        fiche = trouver_salarie(company_id, nir)
        if not fiche or not fiche.get("id"):
            if _sort_au_mois_de_bascule(mois_du_salarie[bascule], bascule):
                partis += 1  # sorti : pas de paie après la bascule
            else:
                sans_fiche.append(nir)
            continue
        ouverture = construire_l_ouverture(
            mois_du_salarie,
            bascule=bascule,
            mois_du_lot=_mois_du_salarie(groupe, nir),
            reglages=reglages,
            lot_id=lot_id,
        )
        ouvertures.append((str(fiche["id"]), ouverture.document))
        if ouverture.a_verifier:
            a_verifier[str(fiche["id"])] = ouverture.a_verifier
    if sans_fiche:
        # Poser la bascule sans eux bloquerait leur premier bulletin (solde
        # d'ouverture absent), sans moyen de le reprendre ensuite : rien n'est posé.
        return {
            **rapport,
            "etat": SANS_FICHE,
            "message": (
                f"{len(sans_fiche)} salarié(s) payé(s) en {mois_en_clair(bascule)} n'ont pas de "
                "fiche dans Martine : les cumuls du cabinet ne sont pas repris. Ne les écartez "
                "pas à l'import, puis redéposez les mêmes fichiers."
            ),
        }
    if not ouvertures:
        return {**rapport, "etat": SANS_SALARIE,
                "message": "Aucun salarié de la DSN n'a de fiche dans Martine : aucun cumul repris."}

    ecrites: list[str] = []
    try:
        for employee_id, document in ouvertures:
            ecrites.append(employee_id)
            client.table("employee_schedules").upsert(
                {
                    "employee_id": employee_id,
                    "company_id": company_id,
                    "year": annee,
                    "month": mois,
                    "cumuls": document,
                },
                on_conflict="employee_id,year,month",
            ).execute()
        client.table("company_payroll_takeover").insert(
            {
                "company_id": company_id,
                "cutoff_year": annee,
                "cutoff_month": mois,
                "source": "dsn",
                "previous_software": None,
                "created_by": user_id,
                "note": (
                    f"Reprise par l'import des DSN jusqu'à {_mm_aaaa(bascule)}"
                    + (f" (lot {lot_id})" if lot_id else "")
                    + f", le {datetime.now(ZoneInfo('Europe/Paris')):%d/%m/%Y}"
                ),
            }
        ).execute()
    except Exception:  # l'import reste validé, la reprise le dit
        logger.exception("Reprise des cumuls de %s échouée", company_id)
        # Sans bascule, pas d'ouverture : celles déjà écrites sont retirées, pour
        # qu'aucun calcul n'enchaîne sur une reprise à moitié posée. Si une bascule
        # existe maintenant (une autre validation de la même société, au même
        # instant), ses ouvertures ne sont pas effacées.
        try:
            deja_posee = bool(
                client.table("company_payroll_takeover").select("company_id")
                .eq("company_id", company_id).limit(1).execute().data
            )
        except Exception:  # noqa: BLE001 - lecture impossible : on retire, par prudence
            deja_posee = False
        for employee_id in ([] if deja_posee else ecrites):
            try:
                client.table("employee_schedules").update({"cumuls": None}).eq(
                    "employee_id", employee_id
                ).eq("year", annee).eq("month", mois).execute()
            except Exception:
                logger.exception("Ouverture de %s non retirée", employee_id)
        return {
            **rapport,
            "etat": ECHEC,
            "message": (
                "Les cumuls du cabinet n'ont pas pu être enregistrés : la date de reprise n'est "
                "pas posée. Redéposez les mêmes fichiers pour recommencer."
            ),
        }

    suivant = _mois_suivant(bascule)
    phrase = (
        f"Cumuls du cabinet repris à fin {mois_en_clair(bascule)} pour {len(ouvertures)} "
        f"salarié(s) : la paie de cette société reprend dans Martine en {mois_en_clair(suivant)}."
    )
    rapport.update(etat=POSEE, message=phrase, salaries=len(ouvertures), sortis=partis)
    if a_verifier:
        rapport["a_verifier"] = a_verifier
    return rapport
