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
from datetime import datetime
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

from app.core.database import get_supabase_admin_client
from app.core.logging import get_logger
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

#: Les états où rien n'a été écrit parce que la société a déjà sa paie.
ETATS_INTOUCHES = (BASCULE_EXISTANTE, BULLETINS_EXISTANTS, CUMULS_EXISTANTS)


def _mm_aaaa(periode: str) -> str:
    return f"{periode[5:7]}/{periode[:4]}"


def _mois_suivant(periode: str) -> str:
    annee, mois = int(periode[:4]), int(periode[5:7])
    return f"{annee + (mois == 12):04d}-{mois % 12 + 1:02d}"


# --- Regroupement des cumuls du lot -------------------------------------------


def regrouper(
    cumul_items: Iterable[Mapping[str, Any]],
    resoudre: Callable[[str], str | None],
) -> dict[str, dict[str, Any]]:
    """{clé de société: {"mois_du_lot", "salaries": {nir: {mois: totaux}}, "sirets",
    "complet"}} depuis les éléments « cumul » du lot.

    `resoudre(siret)` rend la société (ou None, société pas encore créée : la clé
    est alors « siret:… »). `complet` est faux si un élément date d'avant la
    reprise des cumuls (aperçu à refaire)."""
    groupes: dict[str, dict[str, Any]] = {}
    # Un même salarié, un même établissement, un même mois déclaré deux fois (DSN
    # « annule et remplace » déposée avec l'originale) : la dernière déclaration
    # compte, jamais la somme des deux.
    par_etablissement: dict[tuple[str, str, str], dict[str, Any]] = {}
    for it in cumul_items:
        if it.get("item_type") not in (None, "cumul"):
            continue
        payload = it.get("mapped_payload") or {}
        siret = str(payload.get("siret") or "")
        periode = str(payload.get("period") or "")
        if not siret or len(periode) < 7:
            continue
        cle = resoudre(siret) or f"siret:{siret}"
        groupe = groupes.setdefault(
            cle, {"mois_du_lot": set(), "salaries": {}, "sirets": set(), "complet": True}
        )
        groupe["sirets"].add(siret)
        groupe["mois_du_lot"].add(periode[:7])
        totaux = payload.get("totaux_reprise")
        if not isinstance(totaux, dict):
            groupe["complet"] = False
            continue
        nir = str(payload.get("nir") or payload.get("employee_key") or "")
        if not nir:
            continue
        par_etablissement[(cle, nir, f"{siret}:{periode[:7]}")] = dict(totaux)
    for (cle, nir, siret_periode), totaux in par_etablissement.items():
        periode = siret_periode.split(":", 1)[1]
        salarie = groupes[cle]["salaries"].setdefault(nir, {})
        deja = salarie.get(periode[:7])
        if deja:
            # Le même salarié sur deux établissements de la société, le même mois.
            fusion = dict(deja)
            for cle_num in ("brut", "net_fiscal", "pas", "heures", "hs_heures", "hs_montant",
                            "net_hs_exonerees", "reduction_generale"):
                fusion[cle_num] = round(float(deja.get(cle_num) or 0) + float(totaux.get(cle_num) or 0), 2)
            for cle_opt in ("smic_reduction", "base_02", "jours_plafond"):
                valeurs = [v for v in (deja.get(cle_opt), totaux.get(cle_opt)) if v is not None]
                fusion[cle_opt] = round(sum(float(v) for v in valeurs), 2) if valeurs else None
            salarie[periode[:7]] = fusion
        else:
            salarie[periode[:7]] = dict(totaux)
    return groupes


def _bascule_du_groupe(groupe: Mapping[str, Any]) -> str | None:
    mois = sorted(groupe.get("mois_du_lot") or [])
    return mois[-1] if mois else None


def _presents_a_la_bascule(groupe: Mapping[str, Any], bascule: str) -> dict[str, dict[str, Any]]:
    return {
        nir: mois
        for nir, mois in (groupe.get("salaries") or {}).items()
        if bascule in mois
    }


def _manquants(groupe: Mapping[str, Any], bascule: str) -> list[str]:
    presents = _presents_a_la_bascule(groupe, bascule)
    return mois_manquants(
        bascule,
        [mois[bascule].get("debut_contrat") for mois in presents.values()],
        groupe.get("mois_du_lot") or [],
    )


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


def projeter(
    cumul_items: Iterable[Mapping[str, Any]],
    sirets_resolus: Mapping[str, str | None],
    *,
    client: Any = None,
) -> list[dict[str, Any]]:
    """Ce que la validation fera des cumuls, société par société, en une phrase."""
    client = client or get_supabase_admin_client()
    groupes = regrouper(cumul_items, lambda siret: sirets_resolus.get(siret))
    projection: list[dict[str, Any]] = []
    for cle, groupe in groupes.items():
        company_id = None if cle.startswith("siret:") else cle
        bascule = _bascule_du_groupe(groupe)
        if not bascule:
            continue
        entree: dict[str, Any] = {
            "company_id": company_id,
            "sirets": sorted(groupe["sirets"]),
            "mois_de_bascule": bascule,
        }
        if not groupe.get("complet", True):
            entree.update(
                etat=APERCU_A_REFAIRE,
                message=(
                    "Cet aperçu date d'avant la reprise des cumuls : redéposez les mêmes "
                    "fichiers pour que Martine reprenne les cumuls du cabinet."
                ),
            )
            projection.append(entree)
            continue
        garde = garde_de_la_societe(company_id, client) if company_id else None
        presents = _presents_a_la_bascule(groupe, bascule)
        manquants = _manquants(groupe, bascule)
        if garde:
            entree.update(etat=garde[0], message=garde[1])
        elif manquants:
            entree.update(etat=PARTIELLE, mois_manquants=manquants, message=_phrase_manquants(manquants, bascule))
        elif not presents:
            entree.update(etat=SANS_SALARIE, message="Aucun salarié payé au dernier mois importé : aucun cumul à reprendre.")
        else:
            suivant = _mois_suivant(bascule)
            entree.update(
                etat=A_POSER,
                salaries=len(presents),
                message=(
                    f"À la validation, Martine reprend les cumuls du cabinet à fin "
                    f"{mois_en_clair(bascule)} pour {len(presents)} salarié(s) : la paie de cette "
                    f"société reprendra dans Martine en {mois_en_clair(suivant)}. Les mois importés "
                    "ne pourront plus être calculés dans Martine."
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
    rapport: dict[str, Any] = {"company_id": company_id}
    bascule = _bascule_du_groupe(groupe)
    if not bascule:
        return {**rapport, "etat": SANS_SALARIE, "message": "Aucun mois importé."}
    rapport["mois_de_bascule"] = bascule
    if not groupe.get("complet", True):
        return {
            **rapport,
            "etat": APERCU_A_REFAIRE,
            "message": (
                "Cet aperçu date d'avant la reprise des cumuls : redéposez les mêmes fichiers "
                "pour que Martine reprenne les cumuls du cabinet."
            ),
        }
    client = client or get_supabase_admin_client()
    garde = garde_de_la_societe(company_id, client)
    if garde:
        return {**rapport, "etat": garde[0], "message": garde[1]}
    manquants = _manquants(groupe, bascule)
    if manquants:
        return {
            **rapport,
            "etat": PARTIELLE,
            "mois_manquants": manquants,
            "message": _phrase_manquants(manquants, bascule),
        }
    presents = _presents_a_la_bascule(groupe, bascule)
    if not presents:
        return {**rapport, "etat": SANS_SALARIE,
                "message": "Aucun salarié payé au dernier mois importé : aucun cumul à reprendre."}

    annee, mois = int(bascule[:4]), int(bascule[5:7])
    reglages = reglages or reglages_de_l_annee(company_id, annee, client)
    ouvertures: list[tuple[str, dict[str, Any]]] = []
    sans_fiche: list[str] = []
    a_verifier: dict[str, list[str]] = {}
    for nir, mois_du_salarie in sorted(presents.items()):
        fiche = trouver_salarie(company_id, nir)
        if not fiche or not fiche.get("id"):
            sans_fiche.append(nir[-4:])
            continue
        ouverture = construire_l_ouverture(
            mois_du_salarie,
            bascule=bascule,
            mois_du_lot=groupe.get("mois_du_lot") or [],
            reglages=reglages,
            lot_id=lot_id,
        )
        ouvertures.append((str(fiche["id"]), ouverture.document))
        if ouverture.a_verifier:
            a_verifier[str(fiche["id"])] = ouverture.a_verifier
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
    if sans_fiche:
        phrase += f" {len(sans_fiche)} salarié(s) sans fiche n'ont pas de cumuls repris."
    rapport.update(
        etat=POSEE,
        message=phrase,
        salaries=len(ouvertures),
        sans_fiche=len(sans_fiche),
    )
    if a_verifier:
        rapport["a_verifier"] = a_verifier
    return rapport
