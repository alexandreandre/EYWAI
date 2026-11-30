"""Solde d'ouverture des cumuls d'un salarié, lu dans les DSN du cabinet (E2, 30/11/2026).

Même doctrine que les reprises de Colorplast, Comitech et Mont Blanc : le passé
appartient à l'ancien logiciel, il ne se recalcule jamais. Au dernier mois
importé (la bascule), Martine écrit pour chaque salarié ce que son générateur
lit dans `employee_schedules.cumuls` du mois précédent, au format qu'il écrit
lui-même (`payslip_run_common.mettre_a_jour_cumuls`) :
`{"periode": {...}, "cumuls": {...}, "reprise": {...}}`.

Chaque cumul suit le cabinet, tel qu'il l'a déclaré, mois par mois :

- brut : rémunération 001 (brut soumis) ; net imposable : 50.002 ; impôt
  prélevé : 50.009 ;
- heures : activité 01 du salaire (53, hors unité 40) ; heures sup : 51 types
  017 et 018 (heures et montants) ; net des heures sup exonérées : 58 type 01 ;
- réduction générale : 81 codes 018 et 106, signés (négatifs) ; le SMIC qu'il
  a retenu : 79 type 01. Ses heures de SMIC (SMIC retenu ÷ SMIC horaire du
  1er janvier) font la base de la régularisation de Martine : l'écart avec les
  heures payées va dans `heures_hors_reduction_generale`, la clé que les
  reprises posent déjà (`calcul_reduction_generale.CLES_POINT_DE_DEPART_REDUCTION`) ;
- plafond de la sécurité sociale : le plafond du mois au prorata des jours
  calendaires déclarés (53 unité 40), ou l'assiette plafonnée (78 base 02) quand
  le brut la dépasse ; tranche 1 : l'assiette plafonnée déclarée ; tranche 2 :
  recalculée sur l'année, min(brut, 8 plafonds) − plafond. La DSN ne porte pas
  d'assiette de tranche 2 Agirc-Arrco (cahier technique 2026.1 : les composants
  « Tranche 2 » du bloc 79 ne valent que pour la prévoyance, base 31, et la base
  52 que pour la RATP ; les cotisations 131 et 146 ne déclarent qu'un montant) ;
- rémunération de la période des congés : la somme des bruts depuis son début,
  seulement si tous ses mois sont dans l'import.

Rien n'est inventé : un mois absent de l'import ne vaut pas zéro (la reprise
ne se fait pas, `mois_manquants`), une base qu'on ne peut pas établir n'est
pas écrite et le rapport le dit.

Module pur : aucune lecture en base. `reprise_des_cumuls` lit, contrôle et écrit.
"""

from __future__ import annotations

import calendar
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.modules.dsn_export.domain.agregats import (
    CODES_PRIME_PARTAGE_VALEUR as _CODES_PPV_DE_L_EXPORT,
)
from app.modules.dsn_import.domain.model import IndividuBlock
from app.modules.dsn_import.domain.rubriques import (
    ACTIVITE_HEURES_PAR_JOUR,
    ACTIVITE_UNITE_JOURS,
    ELEMENT_REVENU_NET_HS_EXONEREES,
    REDUCTION_GENERALE_COT_CODES,
)

#: La marque des cumuls écrits par cette reprise (`reprise.source`) : la seule
#: écriture de cumuls que la reprise d'un nouvel import peut remplacer.
SOURCE_REPRISE_DSN = "DSN importées"

#: Clés de la base de la réduction posée par une reprise (calcul_reduction_generale).
CLE_HEURES_HORS_REDUCTION = "heures_hors_reduction_generale"

#: Unité 40 de l'activité 53 : jours calendaires du plafond (CCH-12 du cahier
#: technique, voir `dsn_export.domain.remuneration_map`).
UNITE_JOURS_PLAFOND = "40"
#: Heures sup : 017 aléatoires, 018 structurelles (`remuneration_map`).
TYPES_HEURES_SUP = ("017", "018")
#: SMIC retenu pour la réduction générale (79 type 01 sous la base 03).
COMPOSANT_SMIC_REDUCTION = "01"
#: Facteur de la tranche 2 Agirc-Arrco (`legal_constants.FACTEUR_PLAFOND_TRANCHE_2`).
FACTEUR_TRANCHE_2 = 8
#: Prime de partage de la valeur, hors brut : les types du bloc 52 que l'export
#: déclare (904, 905, 906 ; `dsn_export.domain.agregats`), une seule liste.
CODES_PRIME_PARTAGE_VALEUR = frozenset(_CODES_PPV_DE_L_EXPORT)
#: Sa clé dans les cumuls : la réduction générale l'ajoute au brut de l'année
#: (`calcul_reduction_generale.CLE_PPV_ANNEE`).
CLE_PPV_ANNEE = "ppv_annee_civile"


def _type(code: Any) -> str:
    texte = str(code or "").strip()
    if " - " in texte:
        texte = texte.split(" - ", 1)[0].strip()
    return texte.zfill(3) if texte.isdigit() and len(texte) <= 3 else texte


def _date_dsn(valeur: Any) -> str | None:
    """« JJMMAAAA » → « AAAA-MM-JJ » ; None si illisible."""
    brut = "".join(ch for ch in str(valeur or "") if ch.isdigit())
    if len(brut) != 8:
        return None
    try:
        return date(int(brut[4:]), int(brut[2:4]), int(brut[:2])).isoformat()
    except ValueError:
        return None


def totaux_du_mois(ind: IndividuBlock) -> dict[str, Any]:
    """Ce que le cabinet a déclaré pour ce salarié dans la DSN d'un mois.

    Les montants s'additionnent sur tous les versements du mois. `smic` et
    `base_02` valent None quand la DSN ne les déclare pas (pas de réduction,
    norme ancienne) : absent n'est pas zéro."""
    brut = net_fiscal = pas = heures = hs_heures = hs_montant = net_hs_exo = rg = ppv = 0.0
    smic: float | None = None
    base_02: float | None = None
    jours_plafond: float | None = None
    debut_contrat: str | None = None
    fin_contrat: str | None = None
    for contrat in ind.contrats:
        debut_contrat = _date_dsn(contrat.date_debut) or debut_contrat
        if contrat.fin_contrat and contrat.fin_contrat.date_fin:
            fin_contrat = _date_dsn(contrat.fin_contrat.date_fin) or fin_contrat
        for ver in contrat.versements:
            net_fiscal += float(ver.net_fiscal or 0.0)
            pas += float(ver.pas or 0.0)
            brut_001 = [r for r in ver.remunerations if _type(r.type_code) == "001"]
            if brut_001:
                brut += sum(float(r.montant or 0.0) for r in brut_001)
            else:
                from app.modules.dsn_import.application.cumuls import (
                    _brut_from_versement,
                )

                brut += _brut_from_versement(ver)
            for rem in ver.remunerations:
                if _type(rem.type_code) in TYPES_HEURES_SUP:
                    hs_heures += float(rem.heures or 0.0)
                    hs_montant += float(rem.montant or 0.0)
            for act in (ver.rubriques or {}).get("activites") or []:
                if not isinstance(act, dict) or str(act.get("type") or "").split(" - ")[0].strip() not in {"01", "1"}:
                    continue
                unite = str(act.get("unite") or "").strip()
                mesure = float(act.get("mesure") or 0.0)
                if unite == UNITE_JOURS_PLAFOND:
                    jours_plafond = (jours_plafond or 0.0) + mesure
                elif unite in ACTIVITE_UNITE_JOURS:
                    heures += mesure * ACTIVITE_HEURES_PAR_JOUR
                else:
                    heures += mesure
            for element in (ver.rubriques or {}).get("elements_revenu_net") or []:
                if str(element.get("type") or "").strip() == ELEMENT_REVENU_NET_HS_EXONEREES:
                    net_hs_exo += float(element.get("montant") or 0.0)
            for base in ver.bases_assujetties:
                if str(base.code or "").strip() == "02":
                    base_02 = (base_02 or 0.0) + float(base.montant or 0.0)
            for composant in ver.composants_base:
                if str(composant.code or "").strip() == COMPOSANT_SMIC_REDUCTION:
                    smic = (smic or 0.0) + float(composant.montant or 0.0)
            for cot in ver.cotisations_individuelles:
                if _type(cot.code) in REDUCTION_GENERALE_COT_CODES:
                    rg += float(cot.montant_patronal or 0.0)
            for prime in ver.primes:
                if _type(prime.code) in CODES_PRIME_PARTAGE_VALEUR:
                    ppv += float(prime.montant or 0.0)
    arrondi = lambda v: None if v is None else round(v, 2)
    return {
        "brut": round(brut, 2),
        "net_fiscal": round(net_fiscal, 2),
        "pas": round(pas, 2),
        "heures": round(heures, 2),
        "hs_heures": round(hs_heures, 2),
        "hs_montant": round(hs_montant, 2),
        "net_hs_exonerees": round(net_hs_exo, 2),
        "reduction_generale": round(rg, 2),
        "ppv": round(ppv, 2),
        "smic_reduction": arrondi(smic),
        "base_02": arrondi(base_02),
        "jours_plafond": arrondi(jours_plafond),
        "debut_contrat": debut_contrat,
        "fin_contrat": fin_contrat,
    }


# --- Mois du lot ----------------------------------------------------------------


def _rang(periode: str) -> int:
    annee, mois = (int(x) for x in periode.split("-")[:2])
    return annee * 12 + mois


def _periode(rang: int) -> str:
    annee, mois = divmod(rang - 1, 12)
    return f"{annee:04d}-{mois + 1:02d}"


def mois_requis(bascule: str, debut_contrat: str | None) -> list[str]:
    """Les mois de l'année civile qu'il faut pour ouvrir à `bascule` : de janvier
    (ou du mois d'entrée du contrat en cours) au mois de bascule."""
    annee = int(bascule[:4])
    premier = _rang(f"{annee:04d}-01")
    if debut_contrat and debut_contrat[:7] > f"{annee:04d}-01":
        premier = max(premier, _rang(debut_contrat[:7]))
    return [_periode(r) for r in range(premier, _rang(bascule) + 1)]


def mois_manquants(
    bascule: str, debuts_de_contrat: Iterable[str | None], mois_presents: Iterable[str]
) -> list[str]:
    """Les mois requis par au moins un salarié présent à la bascule, absents du lot."""
    presents = set(mois_presents)
    manquants: set[str] = set()
    for debut in debuts_de_contrat:
        manquants.update(m for m in mois_requis(bascule, debut) if m not in presents)
    return sorted(manquants)


MOIS_FR = (
    "janvier", "février", "mars", "avril", "mai", "juin",
    "juillet", "août", "septembre", "octobre", "novembre", "décembre",
)


def mois_en_clair(periode: str) -> str:
    """« 2026-03 » → « mars 2026 »."""
    try:
        annee, mois = (int(x) for x in periode.split("-")[:2])
        return f"{MOIS_FR[mois - 1]} {annee}"
    except (ValueError, IndexError):
        return periode


def liste_en_clair(periodes: list[str]) -> str:
    """« janvier, mars et avril 2026 » (l'année une fois quand elle est commune)."""
    if not periodes:
        return ""
    annees = {p[:4] for p in periodes}
    noms = (
        [MOIS_FR[int(p[5:7]) - 1] for p in periodes]
        if len(annees) == 1
        else [mois_en_clair(p) for p in periodes]
    )
    suffixe = f" {next(iter(annees))}" if len(annees) == 1 else ""
    if len(noms) == 1:
        return noms[0] + suffixe
    return ", ".join(noms[:-1]) + " et " + noms[-1] + suffixe


# --- Ouverture ----------------------------------------------------------------


@dataclass(frozen=True)
class Reglages:
    """Ce que l'ouverture lit ailleurs que dans la DSN, pour l'année de la bascule."""

    #: SMIC horaire du 1er janvier que la réduction générale retient (barème).
    smic_horaire: float | None
    #: Plafond mensuel de la sécurité sociale (`legal_constants.PSS_MENSUEL_PAR_ANNEE`).
    pss_mensuel: float | None
    #: Mois de début de la période de référence des congés de la société.
    debut_periode_conges: int = 6


@dataclass
class Ouverture:
    """Le solde d'ouverture d'un salarié, et ce qu'il faut en dire."""

    document: dict[str, Any]
    a_verifier: list[str] = field(default_factory=list)


def _plafond_du_mois(periode: str, totaux: Mapping[str, Any], pss: float) -> float:
    """Le plafond du mois : l'assiette plafonnée quand le brut la dépasse (c'est
    alors le plafond que le cabinet a appliqué), sinon le plafond mensuel au
    prorata des jours calendaires déclarés, sinon des dates du contrat."""
    brut = float(totaux.get("brut") or 0.0)
    base_02 = totaux.get("base_02")
    if base_02 is not None and float(base_02) < brut - 0.005:
        return round(float(base_02), 2)
    annee, mois = (int(x) for x in periode.split("-")[:2])
    jours_du_mois = calendar.monthrange(annee, mois)[1]
    jours = totaux.get("jours_plafond")
    if jours is None:
        premier, dernier = date(annee, mois, 1), date(annee, mois, jours_du_mois)
        debut = totaux.get("debut_contrat")
        fin = totaux.get("fin_contrat")
        if debut and debut > premier.isoformat():
            premier = date.fromisoformat(debut)
        if fin and fin < dernier.isoformat():
            dernier = date.fromisoformat(fin)
        jours = max(0, (dernier - premier).days + 1)
    jours = min(float(jours), float(jours_du_mois))
    if jours >= jours_du_mois:
        return round(pss, 2)
    return round(pss * jours / jours_du_mois, 2)


def _bornes_periode_conges(bascule: str, debut_mois: int) -> tuple[str, str]:
    """(premier mois, dernier jour) de la période de congés qui contient la bascule."""
    from app.modules.payroll.engine.reference_remuneration import (
        get_cp_reference_period_bounds,
    )

    annee, mois = (int(x) for x in bascule.split("-")[:2])
    debut, fin = get_cp_reference_period_bounds(
        date(annee, mois, calendar.monthrange(annee, mois)[1]), start_month=debut_mois
    )
    return debut.isoformat(), fin.isoformat()


def construire_l_ouverture(
    mois: Mapping[str, Mapping[str, Any]],
    *,
    bascule: str,
    mois_du_lot: Iterable[str],
    reglages: Reglages,
    lot_id: str | None = None,
) -> Ouverture:
    """Le solde d'ouverture à la fin de `bascule` (« AAAA-MM ») d'un salarié.

    `mois` : {« AAAA-MM »: `totaux_du_mois`} du salarié, tous mois du lot ;
    `mois_du_lot` : les mois dont la DSN de sa société est dans le lot (un mois
    du lot sans lui est un mois sans paie déclarée : zéro, c'est le fait du
    cabinet). L'appelant a contrôlé qu'aucun mois requis ne manque.
    """
    annee = int(bascule[:4])
    dernier = mois.get(bascule) or {}
    debut_contrat = dernier.get("debut_contrat")
    requis = mois_requis(bascule, debut_contrat)
    repris = [m for m in requis if m in mois]
    a_verifier: list[str] = []

    def somme(cle: str, periodes: Iterable[str] = repris) -> float:
        return round(sum(float(mois[m].get(cle) or 0.0) for m in periodes), 2)

    brut = somme("brut")
    heures = somme("heures")
    net_hs_exo = somme("net_hs_exonerees")
    cumuls: dict[str, Any] = {
        "brut_total": brut,
        "brut_annee_civile": brut,
        "net_imposable": somme("net_fiscal"),
        "impot_preleve_a_la_source": somme("pas"),
        "heures_remunerees": heures,
        "heures_supplementaires_remunerees": somme("hs_heures"),
        "montant_hs_remunerees": somme("hs_montant"),
        "montant_net_hs_exonerees_cumul": net_hs_exo,
        "hs_exonerees_ir_cumul": net_hs_exo,
        "reduction_generale_patronale": somme("reduction_generale"),
    }
    ppv = somme("ppv")
    if ppv:
        # La PPV exonérée entre dans la rémunération de la réduction générale.
        cumuls[CLE_PPV_ANNEE] = ppv

    # Réduction générale : la base du cabinet, ses heures de SMIC.
    avec_smic = [m for m in repris if mois[m].get("smic_reduction") is not None]
    if avec_smic:
        if reglages.smic_horaire and reglages.smic_horaire > 0:
            heures_smic = sum(
                float(mois[m]["smic_reduction"]) / reglages.smic_horaire for m in avec_smic
            )
            heures_payees = sum(float(mois[m].get("heures") or 0.0) for m in avec_smic)
            # Au dix-millième d'heure : le SMIC de Martine retombe alors sur celui
            # du cabinet au centime (12 € × 0,00005 h < 0,1 centime).
            hors = round(heures_payees - heures_smic, 4)
            if hors:
                cumuls[CLE_HEURES_HORS_REDUCTION] = hors
        else:
            a_verifier.append(
                "SMIC horaire de l'année introuvable : la réduction générale repart des "
                "heures payées, pas du SMIC retenu par le cabinet."
            )
    if cumuls["reduction_generale_patronale"] and round(
        heures - float(cumuls.get(CLE_HEURES_HORS_REDUCTION) or 0.0), 2
    ) <= 0:
        a_verifier.append(
            "Réduction générale déclarée sans heures de SMIC : le premier bulletin "
            "refusera de la calculer tant que les heures ne sont pas complétées."
        )

    # Tranches Agirc-Arrco : plafond cumulé, tranche 1 déclarée, tranche 2.
    if reglages.pss_mensuel:
        plafonds = round(
            sum(_plafond_du_mois(m, mois[m], reglages.pss_mensuel) for m in repris), 2
        )
        tranche_1 = round(
            sum(
                float(mois[m]["base_02"])
                if mois[m].get("base_02") is not None
                else min(
                    float(mois[m].get("brut") or 0.0),
                    _plafond_du_mois(m, mois[m], reglages.pss_mensuel),
                )
                for m in repris
            ),
            2,
        )
        cumuls.update(
            {
                "cumul_brut_agirc_arrco": brut,
                "cumul_pss_agirc_arrco": plafonds,
                "cumul_tranche_1_appliquee": tranche_1,
                "cumul_tranche_2_appliquee": round(
                    max(0.0, min(brut, FACTEUR_TRANCHE_2 * plafonds) - plafonds), 2
                ),
            }
        )
    else:
        a_verifier.append(
            f"Plafond de la sécurité sociale {annee} inconnu : les tranches de retraite "
            "complémentaire repartent du premier mois calculé par Martine."
        )

    # Rémunération de la période des congés : seulement si tous ses mois sont là.
    debut_cp, fin_cp = _bornes_periode_conges(bascule, reglages.debut_periode_conges)
    premier_cp = debut_cp[:7]
    if debut_contrat and debut_contrat[:7] > premier_cp:
        premier_cp = debut_contrat[:7]
    mois_cp = [_periode(r) for r in range(_rang(premier_cp), _rang(bascule) + 1)]
    presents = set(mois_du_lot)
    if all(m in presents for m in mois_cp):
        cumuls["brut_reference_n_1"] = somme("brut", [m for m in mois_cp if m in mois])
        cumuls["brut_reference_period_start"] = debut_cp
        cumuls["brut_reference_period_end"] = fin_cp
    else:
        a_verifier.append(
            "Rémunération de la période des congés incomplète (DSN depuis "
            f"{mois_en_clair(premier_cp)} absentes) : l'indemnité de congés se calculera "
            "au maintien de salaire, et le bulletin le dira."
        )

    reprise: dict[str, Any] = {
        "logiciel_precedent": None,
        "source": SOURCE_REPRISE_DSN,
        "mois_de_bascule": bascule,
        "mois_repris": [int(m[5:7]) for m in repris],
        "fait_foi": True,
    }
    if lot_id:
        reprise["lot_d_import"] = lot_id
    if debut_contrat and debut_contrat[:7] > f"{annee:04d}-01":
        reprise["contrat_en_cours_depuis"] = debut_contrat
    if a_verifier:
        reprise["a_verifier"] = list(a_verifier)
    return Ouverture(
        document={
            "periode": {"annee_en_cours": annee, "dernier_mois_calcule": int(bascule[5:7])},
            "cumuls": cumuls,
            "reprise": reprise,
        },
        a_verifier=a_verifier,
    )
