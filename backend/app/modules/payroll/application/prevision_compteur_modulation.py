"""Ce que le bulletin paiera en heures sup (ou en heures complémentaires, pour un
temps partiel), au compteur de modulation reporté.

L'écran d'avant paie comptait les heures faites au-delà du planning, jour par
jour, sans retirer les jours en dessous ni ce qui part au compteur : chez
Cartol, « 28,4 h » pour 18,97 h payées (retour d'Elsa du 09/12/2026). La
prévision lit les mêmes jours que le bulletin (`jours_du_bulletin`), fait le
même bilan des semaines (`bilan_du_compteur_reporte`) et le même compteur
(`compteur_reporte_du_mois`) : le chiffre annoncé est celui que le bulletin
paiera tant que rien ne change au calendrier.

Lecture seule : aucun mouvement n'est écrit.
"""

from __future__ import annotations

import contextvars
import logging
from collections.abc import Iterable, Mapping
from typing import Any
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from app.core.database import supabase

logger = logging.getLogger(__name__)

#: Lectures en parallèle (quelques requêtes par salarié).
_FILS = 16


@dataclass(frozen=True)
class PrevisionCompteur:
    """Le compteur du mois tel que le bulletin le tiendra."""

    solde_avant: float
    heures_du_mois: float
    paye_25: float
    paye_50: float
    solde_apres: float
    #: None : salarié « toujours au compteur », rien n'est payé.
    plafond: float | None
    #: Dernier bulletin du contrat : tout le solde positif est payé.
    sortie: bool
    #: Heures saisies à la main : elles seules sont payées.
    heures_saisies: bool
    #: Dernier mois de la période de modulation : solde payé, manque effacé.
    fin_de_periode: bool = False
    manque_efface: float = 0.0
    #: Temps partiel : payées en heures complémentaires (à 10 %, à 25 %).
    complementaires_10: float = 0.0
    complementaires_25: float = 0.0
    #: Seules les heures complémentaires sont saisies à la main : les heures sup du
    #: compteur restent payées d'office.
    seules_complementaires_saisies: bool = False

    @property
    def heures_sup(self) -> float:
        return round(self.paye_25 + self.paye_50, 2)

    @property
    def complementaires(self) -> float:
        return round(self.complementaires_10 + self.complementaires_25, 2)

    @property
    def paye(self) -> float:
        return round(self.heures_sup + self.complementaires, 2)


def societe_au_compteur_reporte(company_id: str) -> bool:
    """La société peut-elle avoir des salariés au compteur reporté ? Le compteur
    d'heures et le crédit « au-delà du modulé » ; la règle de chaque salarié
    tranche ensuite (`est_au_compteur_reporte`)."""
    from app.modules.modulation.infrastructure import repository as mod_repo

    reglages = mod_repo.get_modulation_settings(company_id)
    return bool(reglages.hour_account_enabled) and (
        reglages.account_credit_source == "surplus_over_modulated"
    )


def prevoir_le_compteur(
    company_id: str,
    employee_id: str,
    year: int,
    month: int,
    *,
    fenetre: Any = None,
) -> PrevisionCompteur | None:
    """Le compteur du mois du salarié, calculé comme au bulletin ; None s'il
    n'est pas au compteur reporté (autre règle, forfait jours, contrat sans
    durée). `fenetre` : la période des variables de la société, si elle est
    déjà lue (une fois pour tous les salariés)."""
    from app.modules.employees.application.contrat_du_mois import (
        fiche_du_mois,
        seuils_dates_du_mois,
        temps_partiel_du_mois,
    )
    from app.modules.modulation.application.payroll_hook import (
        bilan_du_compteur_reporte,
        compteur_reporte_du_mois,
        est_au_compteur_reporte,
        reglages_du_salarie,
    )
    from app.modules.payroll.application.compensation_semaines import (
        bornes_du_contrat,
        debut_du_contrat_en_cours,
    )
    from app.modules.payroll.application.periode_variables_service import (
        resoudre_fenetre_variables,
    )
    from app.modules.payroll.documents.bulletin_par_contrat import variables_du_bulletin
    from app.modules.payroll.documents.payslip_generator import (
        heures_sup_saisies_du_mois,
        jours_du_bulletin,
        mois_lus_par_le_bulletin,
        resolve_date_sortie,
    )
    from app.modules.payroll.documents.payslip_run_heures import heures_sup_saisies
    from app.shared.domain.periode_variables import fin_au_depart

    fiche = (
        supabase.table("employees")
        .select("*")
        .eq("id", employee_id)
        .single()
        .execute()
        .data
    )
    if not fiche:
        return None
    from app.shared.domain.employment_rules import is_forfait_jour

    if is_forfait_jour(fiche.get("statut"), fiche.get("is_forfait_jour")):
        # Le forfait jours n'a pas de compteur d'heures (son générateur n'en tient pas).
        return None
    # La fiche du mois et la date de sortie, comme au bulletin (seuils datés compris).
    seuils_dates = seuils_dates_du_mois(fiche, year, month, None)
    fiche_entiere = fiche
    fiche = fiche_du_mois(fiche, year, month, None)
    fiche = {**fiche, "exit_last_working_day": resolve_date_sortie(fiche)}
    duree_hebdo = float(fiche.get("duree_hebdomadaire") or 0.0)
    if duree_hebdo <= 0:
        return None
    # Les réglages du salarié, lus une fois pour les trois étapes.
    reglages = reglages_du_salarie(str(company_id), employee_id)
    if not est_au_compteur_reporte(company_id, employee_id, duree_hebdo, settings=reglages):
        return None

    mois = mois_lus_par_le_bulletin(year, month)
    lignes = (
        supabase.table("employee_schedules")
        .select("year, month, planned_calendar, actual_hours, payroll_events")
        .eq("employee_id", employee_id)
        .in_("year", [m["year"] for m in mois])
        .in_("month", [m["month"] for m in mois])
        .execute()
    )
    par_mois = {(r["year"], r["month"]): r for r in (lignes.data or [])}
    jours = jours_du_bulletin(employee_id, fiche, par_mois, mois)

    if fenetre is None:
        fenetre = resoudre_fenetre_variables(str(company_id), year, month)
    fin = fin_au_depart(fenetre.fin, year, month, resolve_date_sortie(fiche))
    contrat = bornes_du_contrat(debut_du_contrat_en_cours(fiche), resolve_date_sortie(fiche))
    bilan = bilan_du_compteur_reporte(
        company_id,
        employee_id,
        jours.prevus,
        jours.reels,
        (fenetre.debut, fin),
        duree_hebdo,
        contrat=contrat,
        settings=reglages,
        duree_par_lundi=seuils_dates,
        temps_partiel=temps_partiel_du_mois(
            fiche_entiere, year, month, entree=contrat[0], sortie=contrat[1]
        ),
    )
    if bilan is None:
        return None

    saisies = variables_du_bulletin(supabase, employee_id, year, month, None).data
    heures_declarees = heures_sup_saisies(heures_sup_saisies_du_mois(saisies))
    complementaires_declarees = complementaires_saisies(saisies)
    compteur, plafond = compteur_reporte_du_mois(
        employee_id,
        year,
        month,
        reglages,
        bilan,
        heures_declarees=heures_declarees,
        complementaires_declarees=complementaires_declarees,
    )
    return PrevisionCompteur(
        solde_avant=compteur.solde_avant,
        heures_du_mois=compteur.heures_du_mois,
        paye_25=compteur.paye_25,
        paye_50=compteur.paye_50,
        solde_apres=compteur.solde_apres,
        plafond=plafond,
        sortie=bool(bilan.get("sortie")),
        heures_saisies=heures_declarees is not None,
        fin_de_periode=compteur.fin_de_periode,
        manque_efface=compteur.manque_efface,
        complementaires_10=compteur.complementaires_10,
        complementaires_25=compteur.complementaires_25,
        seules_complementaires_saisies=heures_declarees is None
        and compteur.temps_partiel is not None
        and complementaires_declarees is not None,
    )


def complementaires_saisies(lignes: Iterable[Mapping[str, Any]] | None) -> tuple[float, float] | None:
    """Les heures complémentaires tapées au bulletin, rangées comme par lui."""
    from app.modules.payroll.engine.corrections_manuelles import (
        heures_complementaires_declarees,
        ranger_heures_complementaires,
    )

    rangees: dict[str, Any] = {}
    for ligne in lignes or []:
        ranger_heures_complementaires(ligne, rangees)
    return heures_complementaires_declarees(rangees)


def prevoir_les_compteurs(
    company_id: str, employee_ids: Iterable[str], year: int, month: int
) -> dict[str, PrevisionCompteur]:
    """Les prévisions de plusieurs salariés, lues en parallèle. Un salarié dont
    la prévision échoue n'en a pas : l'écran garde alors son message d'écart."""
    ids = list(dict.fromkeys(str(e) for e in employee_ids))
    if not ids:
        return {}
    from app.modules.payroll.application.periode_variables_service import (
        resoudre_fenetre_variables,
    )

    # La période de la société, lue une fois pour tous ; si la lecture échoue,
    # chaque prévision la relit (et échoue seule).
    try:
        fenetre = resoudre_fenetre_variables(str(company_id), year, month)
    except Exception:
        logger.warning("Période des variables non lue pour la prévision", exc_info=True)
        fenetre = None

    def une(eid: str) -> tuple[str, PrevisionCompteur | None]:
        try:
            return eid, prevoir_le_compteur(company_id, eid, year, month, fenetre=fenetre)
        except Exception:
            logger.warning(
                "Prévision du compteur de modulation impossible (%s)",
                eid,
                exc_info=True,
            )
            return eid, None

    # Une copie du contexte de l'appelant par salarié, faite dans le fil
    # appelant (comme l'aperçu du fractionnement) : lecture seule.
    with ThreadPoolExecutor(max_workers=min(_FILS, len(ids))) as fils:
        futurs = [fils.submit(contextvars.copy_context().run, une, eid) for eid in ids]
        resultats = [f.result() for f in futurs]
    return {eid: p for eid, p in resultats if p is not None}


def _h(valeur: float) -> str:
    """12,5 h ; 14 h ; −3,25 h."""
    texte = f"{abs(valeur):.2f}".rstrip("0").rstrip(".").replace(".", ",")
    return f"{'−' if valeur < 0 else ''}{texte} h"


def _payees_en(prevision: PrevisionCompteur, entre: str) -> str:
    """« 5 h à payer en heures sup (dont 1 h à 50 %) et 3 h en heures
    complémentaires (dont 1 h à 25 %) » ; `entre` : « à payer », « saisies… »."""
    morceaux = []
    if prevision.heures_sup > 0 or prevision.complementaires <= 0:
        texte = f"{_h(prevision.heures_sup)}{entre} en heures sup"
        if prevision.paye_50 > 0:
            texte += f" (dont {_h(prevision.paye_50)} à 50 %)"
        morceaux.append(texte)
    if prevision.complementaires > 0:
        texte = f"{_h(prevision.complementaires)}{'' if morceaux else entre} en heures complémentaires"
        if prevision.complementaires_25 > 0:
            texte += f" (dont {_h(prevision.complementaires_25)} à 25 %)"
        morceaux.append(texte)
    return " et ".join(morceaux)


def phrase_du_compteur(prevision: PrevisionCompteur) -> str:
    """Ce que le bulletin fera des heures du mois, en clair."""
    mois = prevision.heures_du_mois
    variation = f"{'+' if mois >= 0 else '−'}{_h(abs(mois))}"
    debut = (
        f"Compteur de modulation : {_h(prevision.solde_avant)} au début, "
        f"{variation} sur la période, {_h(prevision.solde_apres)} ensuite"
    )
    if prevision.heures_saisies:
        paye = _payees_en(prevision, " saisies à la main, payées")
    elif prevision.seules_complementaires_saisies:
        paye = f"{_h(prevision.complementaires)} saisies à la main, payées en heures complémentaires"
        if prevision.complementaires_25 > 0:
            paye += f" (dont {_h(prevision.complementaires_25)} à 25 %)"
        if prevision.heures_sup > 0:
            paye += f", et {_h(prevision.heures_sup)} à payer en heures sup"
    elif prevision.paye > 0:
        paye = _payees_en(prevision, " à payer")
        if prevision.sortie:
            paye += ", tout le compteur étant payé au départ"
        elif prevision.fin_de_periode:
            paye += ", tout le compteur étant payé en fin de période de modulation"
    elif prevision.fin_de_periode:
        paye = "fin de la période de modulation, rien à payer"
        if prevision.manque_efface > 0:
            paye += f" : le manque de {_h(prevision.manque_efface)} est effacé, sans retenue"
    elif prevision.plafond is None:
        paye = "rien à payer, le salarié est réglé « toujours au compteur »"
    else:
        paye = "rien à payer"
    return f"{debut} : {paye}."
