"""Lectures du dixième ; les montants se calculent dans le seul domaine pur.

L'historique destiné au moteur est injecté à ses deux entrées de cumuls,
jamais relu par calcul_conges. Aucun cumul repris n'est réécrit.
"""
from __future__ import annotations

import copy
import logging
from collections.abc import Mapping
from dataclasses import asdict
from datetime import date, timedelta
from typing import Any

from app.shared.domain.dixieme_conges import (
    DIXIEME_NON_COMPARE,
    BaseDixieme,
    calculer_base_periode,
    est_libelle_absence,
    part_reconstituee,
    texte_normalise,
)

CLE_REFERENCE_DIXIEME = "reference_dixieme_conges"
logger = logging.getLogger(__name__)


def lignes_pour_dixieme(donnees: Mapping[str, Any], *, importe: bool = False) -> list[dict]:
    """Les deux blocs, codés par l'inventaire stable pour un bulletin Martine."""
    from app.modules.payroll.engine.codes_des_lignes import code_de_ligne_de_gain

    lignes = []
    for bloc in ("calcul_du_brut", "details_absences"):
        lignes_codees = []
        for ligne in donnees.get(bloc) or []:
            if isinstance(ligne, Mapping):
                code = str(ligne.get("code_dixieme") or ligne.get("code") or "")
                if not code.startswith("brut:"):
                    code = code_de_ligne_de_gain(ligne) or ""
                lignes_codees.append((ligne, code))
        groupe_absences: list[tuple[float, float]] = []
        for ligne, code in lignes_codees:
            copie = dict(ligne)
            famille = code.split(":")[1] if code.startswith("brut:") else ""
            if not importe:
                copie["code_dixieme"] = code or None
                if famille in {"retenue_absence_integrale", "retenue_absence_mois_complet", "complement_absence_integrale", "reduction_hs_absence", "absences_mois_precedent_non_retenues"}:
                    # Dans calcul_brut, les CP sont retenus ensuite, avec
                    # leurs propres HS. Cette retenue concerne les autres absences.
                    copie["dixieme_hors_conges_payes"] = True
            elif famille == "reduction_hs_absence" and groupe_absences:
                # Une retenue d'HS clôt le groupe d'absences qui la précède.
                # Les CP, avant le salaire de base, ont leur groupe propre ;
                # le groupe suivant peut mêler maladie, AT et jours non payés.
                # La ventilation suit leurs retenues, jamais la dernière ligne
                # seule ni les absences d'un autre groupe (PDF vérifiés).
                retenues = sum(perte for perte, _ in groupe_absences)
                copie["dixieme_part_reconstituee"] = sum(perte * part for perte, part in groupe_absences) / retenues
            texte = texte_normalise(ligne.get("libelle"))
            if ligne.get("perte") and est_libelle_absence(texte):
                groupe_absences.append((float(ligne["perte"]), part_reconstituee(texte)))
            else:
                groupe_absences = []
            lignes.append(copie)
    return lignes


def lire_bulletins_reference(
    client: Any, employee_id: str, debut: date, fin: date, *, contract_period_id: str | None = None,
) -> list[dict]:
    if fin < debut:
        return []
    resultat = []
    decalage = 0
    while True:
        requete = (client.table("payslips").select("year, month, origine, payslip_data")
                   .eq("employee_id", employee_id).gte("year", debut.year).lte("year", fin.year))
        requete = requete.eq("contract_period_id", contract_period_id) if contract_period_id else requete.is_("contract_period_id", "null")
        lot = requete.order("id").range(decalage, decalage + 499).execute().data or []
        for ligne in lot:
            cle = (int(ligne["year"]), int(ligne["month"]))
            if not (debut.year, debut.month) <= cle <= (fin.year, fin.month):
                continue
            data = ligne.get("payslip_data") or {}
            resultat.append({"annee": cle[0], "mois": cle[1], "brut": data.get("salaire_brut"),
                             "importe": ligne.get("origine") == "importe",
                             "lignes": lignes_pour_dixieme(data, importe=ligne.get("origine") == "importe")})
        if len(lot) < 500:
            return resultat
        decalage += 500


def _imbrique(cumuls: dict | None) -> dict:
    return (cumuls.get("cumuls", cumuls) or {}) if isinstance(cumuls, dict) else {}


def base_de_reference(
    client: Any, employee_id: str, debut: date, fin: date, *,
    cumuls: dict | None = None, lire_cumul: bool = True,
    entree: date | None = None, contract_period_id: str | None = None,
) -> BaseDixieme:
    debut_effectif = max(debut, entree) if entree else debut
    if fin < debut_effectif:
        return BaseDixieme(0.0)
    bulletins = lire_bulletins_reference(client, employee_id, debut_effectif, fin, contract_period_id=contract_period_id)
    dernier_repris = any(b["importe"] and (b["annee"], b["mois"]) == (fin.year, fin.month) for b in bulletins)
    if lire_cumul and cumuls is None and not contract_period_id and not dernier_repris:
        lignes = (client.table("employee_schedules").select("cumuls").eq("employee_id", employee_id)
                  .eq("year", fin.year).eq("month", fin.month).execute().data or [])
        cumuls = lignes[0].get("cumuls") if lignes else None
    c = _imbrique(cumuls)
    brut = None
    debut_cumul = str(c.get("brut_reference_period_start") or "")[:10]
    fin_cumul = str(c.get("brut_reference_period_end") or "")[:10]
    periode_identifiee = debut_cumul == debut.isoformat() or (
        not debut_cumul and fin_cumul == fin.isoformat()
    )
    if not contract_period_id and not dernier_repris and periode_identifiee:
        valeur = c.get("brut_reference_n_1")
        # Le cumul de l'année civile (janvier à mai) ne vaut pas une période
        # commencée l'année d'avant : base inconnue plutôt que cinq mois lus pour douze.
        cumul_de_l_annee = (
            debut_effectif.year < fin.year
            and isinstance(c.get("brut_total"), (int, float))
            and valeur == c.get("brut_total")
        )
        if isinstance(valeur, (int, float)) and not cumul_de_l_annee:
            brut = float(valeur)
    return calculer_base_periode(bulletins, debut=debut_effectif, fin=fin, brut_repris=brut)


def _jour(valeur: Any) -> date | None:
    try:
        return date.fromisoformat(str(valeur or "")[:10])
    except ValueError:
        return None


#: Prescription des salaires (C. trav. L3245-1) : trois ans glissants avant le mois.
MOIS_DE_VALORISATION_RELUS = 36


def _rang(annee: int, mois: int) -> int:
    return annee * 12 + mois - 1


def _mois_relu(annee: int, mois: int, *, year: int, month: int, debut_contrat: date | None) -> bool:
    """Un mois d'avant le bulletin, des trois dernières années, du contrat en cours."""
    rang = _rang(annee, mois)
    if not _rang(year, month) - MOIS_DE_VALORISATION_RELUS <= rang < _rang(year, month):
        return False
    return debut_contrat is None or rang >= _rang(debut_contrat.year, debut_contrat.month)


def debut_du_contrat_en_cours(employee: Mapping[str, Any]) -> date | None:
    """Le début d'exécution, à défaut la date d'entrée de la fiche (comme
    `employment_rules.premier_mois_du_contrat`)."""
    return _jour(employee.get("date_debut_execution") or employee.get("hire_date"))


def lire_historique_valorisation(
    client: Any, employee_id: str, year: int, month: int, *,
    contract_period_id: str | None = None, debut_contrat: date | None = None,
) -> list[dict[str, Any]]:
    """CP-MAINT : ce que les bulletins d'avant le mois ont gardé (écart) et versé
    (régularisation, plancher du CDD), lu dans leur bloc `valorisation_conges`,
    quel que soit le réglage du moment. Seulement le contrat en cours (période ≥
    son début, contrat nul compris : une réembauche sur la même fiche n'hérite
    de rien), sur trois ans glissants.

    Un bulletin d'avant le 28/12/2026 dit le dixième non calculable dans ses
    alertes, pas dans son bloc : on lit les deux."""
    from app.modules.payroll.engine.valorisation_conges import (
        CLE_BULLETIN,
        CLE_DIXIEME_A_VERIFIER,
        CODE_ALERTE_DIXIEME_A_VERIFIER,
        mouvement_du_bulletin,
    )

    mouvements = []
    decalage = 0
    while True:
        requete = (client.table("payslips").select(
                       f"year, month, valorisation:payslip_data->{CLE_BULLETIN}, alertes:payslip_data->alertes_baremes")
                   .eq("employee_id", employee_id)
                   .gte("year", year - MOIS_DE_VALORISATION_RELUS // 12).lte("year", year))
        requete = requete.eq("contract_period_id", contract_period_id) if contract_period_id else requete.is_("contract_period_id", "null")
        lot = requete.order("id").range(decalage, decalage + 499).execute().data or []
        for ligne in lot:
            annee, mois = int(ligne["year"]), int(ligne["month"])
            if _mois_relu(annee, mois, year=year, month=month, debut_contrat=debut_contrat):
                mouvement = mouvement_du_bulletin(annee, mois, ligne.get("valorisation"))
                if mouvement is not None:
                    if any(isinstance(a, Mapping) and a.get("code") == CODE_ALERTE_DIXIEME_A_VERIFIER
                           for a in ligne.get("alertes") or []):
                        mouvement[CLE_DIXIEME_A_VERIFIER] = True
                    mouvements.append(mouvement)
        if len(lot) < 500:
            return sorted(mouvements, key=lambda m: (m["annee"], m["mois"]))
        decalage += 500


def reste_du_de_la_societe(
    client: Any, company_id: str, mois_debut: int, *, annee: int, mois: int,
) -> dict[str, Any]:
    """CP-MAINT : le reste dû au plus avantageux des écarts gardés, contrat en
    cours de chaque salarié, trois ans glissants avant le mois (écran des
    paramètres de paie, avant de quitter le maintien)."""
    from app.modules.payroll.engine.valorisation_conges import (
        CLE_BULLETIN,
        mouvement_du_bulletin,
        reste_du_total,
    )

    debuts: dict[Any, date | None] = {}
    decalage = 0
    while True:
        lot = (client.table("employees").select("id, hire_date, date_debut_execution")
               .eq("company_id", company_id).order("id").range(decalage, decalage + 499).execute().data or [])
        debuts.update({ligne["id"]: debut_du_contrat_en_cours(ligne) for ligne in lot})
        if len(lot) < 500:
            break
        decalage += 500
    par_salarie: dict[Any, list[dict[str, Any]]] = {}
    decalage = 0
    while True:
        lot = (client.table("payslips")
               .select(f"employee_id, year, month, valorisation:payslip_data->{CLE_BULLETIN}")
               .eq("company_id", company_id).is_("contract_period_id", "null")
               .gte("year", annee - MOIS_DE_VALORISATION_RELUS // 12)
               .order("id").range(decalage, decalage + 499).execute().data or [])
        for ligne in lot:
            salarie, a, m = ligne.get("employee_id"), int(ligne["year"]), int(ligne["month"])
            # Les trois ans avant le mois, et le mois lui-même : l'écran regarde
            # tout ce qui est déjà gardé, brouillon du mois compris.
            debut = debuts.get(salarie)
            dans_le_contrat = debut is None or _rang(a, m) >= _rang(debut.year, debut.month)
            if salarie not in debuts or not (
                _mois_relu(a, m, year=annee, month=mois, debut_contrat=debut)
                or ((a, m) == (annee, mois) and dans_le_contrat)
            ):
                continue
            mouvement = mouvement_du_bulletin(a, m, ligne.get("valorisation"))
            if mouvement is not None:
                par_salarie.setdefault(salarie, []).append(mouvement)
        if len(lot) < 500:
            break
        decalage += 500
    dus = {s: r for s, r in ((s, reste_du_total(m, mois_debut)) for s, m in par_salarie.items()) if r >= 0.01}
    return {"montant": round(sum(dus.values()), 2), "salaries": len(dus)}


def preparer_cumuls_dixieme(
    client: Any, employee_data: dict, company_id: str, year: int, month: int, cumuls: dict,
    *, contract_period_id: str | None = None,
) -> dict:
    """Une photographie séparée des cumuls déclarés, sans modifier l'entrée.

    Les bases passent dans le JSON des cumuls déjà intercepté par le bac à
    sable. Cette photographie de lecture est retirée des cumuls produits.
    """
    sortie = copy.deepcopy(cumuls)
    try:
        from app.modules.absences.application.queries import (
            get_absence_balances_for_payslip,
        )
        from app.modules.absences.infrastructure.leave_settings_repository import (
            get_leave_policy,
        )

        policy = get_leave_policy(company_id)
        mois_debut = int(policy.cp_reference_period_start_month or 6)
        annee = year if month >= mois_debut else year - 1
        debut_n = date(annee, mois_debut, 1)
        debut_n1 = date(annee - 1, mois_debut, 1)
        avant = date(year, month, 1) - timedelta(days=1)
        entree = _jour(employee_data.get("hire_date"))
        eid = str(employee_data["id"])
        # Acquis au mois de paie, prises arrêtées AVANT le mois : le stock
        # disponible n'a pas encore consommé le congé à indemniser.
        compteurs = get_absence_balances_for_payslip(eid, year, month, date_fin_prises=avant) or {}
        precedent = base_de_reference(client, eid, debut_n1, debut_n - timedelta(days=1), entree=entree, contract_period_id=contract_period_id)
        courant = base_de_reference(client, eid, debut_n, avant, cumuls=cumuls, lire_cumul=False, entree=entree, contract_period_id=contract_period_id)
        unite = getattr(policy, "cp_counting_unit", "ouvrable")
        reference = {"coefficient_jours_evenements": 1.0 if unite == "ouvre" else 1.2,
                     "periode_precedente": {**asdict(precedent), "debut": debut_n1.isoformat()},
                     "periode_en_cours": {**asdict(courant), "debut": debut_n.isoformat()},
                     "alertes": []}
        if entree and any(mot in str(employee_data.get("contract_type") or "").lower() for mot in ("cdd", "interim", "intérim")):
            reference["contrat"] = asdict(base_de_reference(
                client, eid, entree, avant, entree=entree, lire_cumul=False,
                contract_period_id=contract_period_id,
            ))
        for cle, compteur in (("periode_precedente", "conges_payes_periode_precedente"), ("periode_en_cours", "conges_payes")):
            p = compteurs.get(compteur) or {}
            reference[cle]["droits"] = max(0.0, float(p.get("acquis") or 0.0))
            reference[cle]["restants"] = max(0.0, float(p.get("solde") or 0.0))
        # La période en cours n'est pas encore clôturée : ne pas comparer ses
        # seuls salaires passés à des droits incluant le mois encore impayé.
        reference["periode_en_cours"]["base_avant_mois"] = courant.base
        reference["periode_en_cours"]["base"] = None
        reference["periode_en_cours"]["alertes"] = ["Congés pris sur la période en cours, non close : dixième non comparé, payés au maintien."]
        # CP-MAINT : les écarts gardés et les régularisations des bulletins d'avant,
        # relus quel que soit le réglage (un retour au défaut ne les efface pas).
        from app.modules.payroll.engine.valorisation_conges import CLE_PHOTOGRAPHIE

        try:
            reference[CLE_PHOTOGRAPHIE] = {
                "lecture": "ok",
                "mois_debut": mois_debut,
                "historique": lire_historique_valorisation(
                    client, eid, year, month, contract_period_id=contract_period_id,
                    debut_contrat=debut_du_contrat_en_cours(employee_data)),
            }
        except Exception as exc:  # noqa: BLE001 — l'alerte dira « non relus »
            logger.warning("Écarts de valorisation des congés illisibles : %s", exc)
            reference[CLE_PHOTOGRAPHIE] = {"lecture": "echec", "mois_debut": mois_debut}
        sortie[CLE_REFERENCE_DIXIEME] = reference
    except Exception as exc:  # noqa: BLE001 — maintien seul explicite, jamais de base inventée
        logger.warning("Référence du dixième indisponible : %s", exc)
        sortie[CLE_REFERENCE_DIXIEME] = {"alertes": [DIXIEME_NON_COMPARE], "contrat": {"base": None}}
    return sortie
