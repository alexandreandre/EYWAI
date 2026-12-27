"""Intégration modulation — calcul paie et compteurs salariés."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta
from collections.abc import Callable, Mapping
from typing import Any

from app.core.database import supabase
from app.modules.modulation.application.hour_account_queries import (
    sync_account_balance_cache,
)
from app.modules.modulation.domain.entities import ModulationSettings
from app.modules.modulation.domain.hour_account_rules import (
    route_hs_for_period,
    sum_hs_from_payroll_events,
)
from app.modules.modulation.domain.rules import (
    compute_balance_hours,
    resolve_modulation_tier,
    theoretical_weekly_hours,
)
from app.modules.modulation.infrastructure import repository as repo


@dataclass(frozen=True)
class ModulationPayrollResult:
    hs_realisees: float = 0.0
    hs_credited: float = 0.0
    hs_paid: float = 0.0
    movement_ids: tuple[str, ...] = ()
    #: Heures de repos créditées (équivalent majoré des heures sup au compteur).
    repos_credite: float = 0.0
    #: La RH a choisi, pour ce mois, de tout payer au lieu de mettre au compteur.
    paye_ce_mois: bool = False
    #: La RH a choisi, pour ce mois, de mettre au compteur (société qui paie).
    au_compteur_ce_mois: bool = False
    #: La règle de la société : l'écran du bulletin offre le choix du mois pour
    #: « tout au compteur » et « tout payer ».
    regle: str = ""
    #: Heures saisies à la main qui restent à payer (25 %, 50 %) ; None sans saisie.
    declaration_restante: tuple[float, float] | None = None
    #: Compteur de modulation reporté : le détail du mois (solde d'avant, heures
    #: du mois, payées, solde d'après, semaines) ; None dans les autres modes.
    compteur_reporte: dict[str, Any] | None = None
    #: Temps partiel au compteur reporté : les heures complémentaires à payer
    #: (`hc1`, `hc2`) et leur compte sur la période (`dixieme`, `payees`).
    complementaires: dict[str, float] | None = None


def _monday_of_week(d: date) -> date:
    return d - timedelta(days=d.weekday())


def build_modulation_weekly_hours_map(
    settings: ModulationSettings,
    year: int,
) -> dict[tuple[int, int], float]:
    """Carte (année ISO, semaine ISO) → heures théoriques modulation."""
    if not settings.enabled:
        return {}
    out: dict[tuple[int, int], float] = {}
    d = date(year, 1, 1)
    end = date(year, 12, 31)
    while d <= end:
        monday = _monday_of_week(d)
        iso = monday.isocalendar()
        key = (iso[0], iso[1])
        if key not in out:
            tier = resolve_modulation_tier(monday, settings)
            out[key] = theoretical_weekly_hours(tier, settings)
        d += timedelta(days=7)
    return out


def _sum_hours_from_actual(actual: dict[str, Any] | None) -> float:
    if not actual or not isinstance(actual, dict):
        return 0.0
    total = 0.0
    for day_data in actual.values():
        if isinstance(day_data, dict):
            total += float(day_data.get("heures_faites") or 0)
        elif isinstance(day_data, (int, float)):
            total += float(day_data)
    return round(total, 2)


def _theoretical_hours_for_year(settings: ModulationSettings, year: int) -> float:
    weekly_map = build_modulation_weekly_hours_map(settings, year)
    return round(sum(weekly_map.values()), 2)


def sync_employee_modulation_counter(
    company_id: str,
    employee_id: str,
    year: int,
    *,
    settings: ModulationSettings | None = None,
    period_credited_hours: float | None = None,
    period_paid_hours: float | None = None,
) -> None:
    """Met à jour le compteur annuel théorique / réalisé / solde + cache compte."""
    settings = settings or repo.get_modulation_settings(company_id)
    if not settings.enabled and not settings.hour_account_enabled:
        return

    actual_total = 0.0
    theoretical = 0.0
    balance = 0.0
    if settings.enabled:
        resp = (
            supabase.table("employee_schedules")
            .select("month, actual_hours")
            .eq("employee_id", employee_id)
            .eq("year", year)
            .execute()
        )
        for row in resp.data or []:
            actual_total += _sum_hours_from_actual(row.get("actual_hours"))
        theoretical = _theoretical_hours_for_year(settings, year)
        balance = compute_balance_hours(theoretical, actual_total)

    account_balance = 0.0
    if settings.hour_account_enabled:
        account_balance = sync_account_balance_cache(company_id, employee_id, year)

    repo.upsert_employee_counter(
        company_id,
        employee_id,
        year,
        theoretical,
        actual_total,
        balance,
        account_balance_hours=account_balance,
        period_credited_hours=period_credited_hours,
        period_paid_hours=period_paid_hours,
    )


def reglages_du_salarie(company_id: str, employee_id: str) -> ModulationSettings:
    """Les réglages du compteur tels qu'ils valent pour ce salarié : sa règle
    d'heures sup propre (« toujours payées », « toujours au compteur ») prend
    la place de celle de la société ; sans règle propre, ceux de la société.

    Sans compteur, rien n'est lu : la règle n'a pas d'effet."""
    settings = repo.get_modulation_settings(company_id)
    if not settings.hour_account_enabled:
        return settings
    regle = repo.get_hs_routing_override(employee_id)
    if regle and regle != settings.hs_routing_policy:
        return replace(settings, hs_routing_policy=regle)
    return settings


def _decision_du_mois(employee_id: str, year: int, month: int) -> dict[str, Any] | None:
    """La décision de la RH pour ce salarié et ce mois (« payer ces heures »).

    Validée ou déjà appliquée par une génération : un recalcul en bac à sable
    (qui ne rouvre rien) doit la lire comme la génération réelle."""
    from app.modules.modulation.infrastructure import overtime_routing_repository as otr_repo

    decision = otr_repo.get_decision(employee_id, year, month)
    if decision and str(decision.get("status")) in ("validated", "applied_payroll"):
        return decision
    return None


#: La règle que le bulletin porte au compteur de modulation reporté.
REGLE_COMPTEUR_REPORTE = "compteur_reporte"
_TYPES_HS = ("travail_hs25", "travail_hs50")
#: Heures complémentaires d'un temps partiel au compteur : elles y vont aussi,
#: heure pour heure, au lieu d'être payées semaine par semaine.
_TYPES_HC = ("travail_hc10", "travail_hc25")
_TYPES_MANQUE_DE_LA_SEMAINE = ("absence_injustifiee_base", "absence_injustifiee_hs25")


def est_au_compteur_reporte(
    company_id: str | None,
    employee_id: str | None,
    duree_hebdo: float,
    *,
    contract_period_id: str | None = None,
    settings: ModulationSettings | None = None,
) -> bool:
    """Ce bulletin a-t-il un bilan du compteur de modulation reporté ? Les mêmes
    conditions que le bilan et le crochet : réglage de la société, règle propre
    du salarié comprise, contrat en heures (temps partiel compris, voir
    `s_applique_au_compteur_reporte`), et pas le bulletin du second contrat
    d'un mois partagé (le crochet ne s'y applique pas)."""
    if not company_id or not employee_id or contract_period_id:
        return False
    from app.modules.modulation.domain.compteur_reporte import (
        est_compteur_reporte,
        s_applique_au_compteur_reporte,
    )

    if not s_applique_au_compteur_reporte(duree_hebdo):
        return False
    if settings is None:
        settings = reglages_du_salarie(str(company_id), str(employee_id))
    return est_compteur_reporte(settings)


def bilan_du_compteur_reporte(
    company_id: str | None,
    employee_id: str | None,
    planned_all: list[dict[str, Any]],
    actual_all: list[dict[str, Any]],
    fenetre: tuple[date, date],
    duree_hebdo: float,
    *,
    contrat: tuple[date | None, date | None] = (None, None),
    settings: ModulationSettings | None = None,
    duree_par_lundi: Mapping[date, float] | None = None,
    temps_partiel: Mapping[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Le bilan des semaines de la fenêtre pour le compteur de modulation
    reporté, sous la forme des saisies du mois ; None hors de ce mode (rien ne
    change alors). Le temps partiel y est, comme chez la RH de Cartol (voir
    `s_applique_au_compteur_reporte`) ; celui qui n'a pas de modulation porte
    la règle « toujours payées » sur sa fiche : heures complémentaires.

    `temps_partiel` (`temps_partiel_du_mois`) : le bilan le porte, et le compteur
    paie alors des heures complémentaires au lieu d'heures sup."""
    if not company_id or not employee_id:
        return None
    from app.modules.modulation.domain.compteur_reporte import (
        bilan_des_semaines,
        ecarts_des_semaines,
        est_compteur_reporte,
        s_applique_au_compteur_reporte,
    )

    # `settings` : les réglages du salarié déjà lus (la prévision de l'écran
    # d'avant paie les lit une fois) ; sinon lus ici.
    if settings is None:
        settings = reglages_du_salarie(str(company_id), str(employee_id))
    if not est_compteur_reporte(settings) or not s_applique_au_compteur_reporte(duree_hebdo):
        return None
    ecarts = ecarts_des_semaines(
        planned_all,
        actual_all,
        fenetre,
        float(duree_hebdo),
        contrat=contrat,
        duree_par_lundi=duree_par_lundi,
    )
    bilan = bilan_des_semaines(ecarts, float(duree_hebdo), duree_par_lundi).en_saisie()
    sortie = contrat[1]
    if sortie is not None and (sortie.year, sortie.month) <= (fenetre[1].year, fenetre[1].month):
        # Dernier bulletin du contrat : le compteur positif est payé en entier
        # (Quadra : « SOLDE MODUL. = 00H » au départ) ; un solde négatif n'est
        # pas retenu.
        bilan["sortie"] = sortie.isoformat()
    if temps_partiel is not None:
        from app.modules.modulation.domain.heures_complementaires import CLE_TEMPS_PARTIEL

        bilan[CLE_TEMPS_PARTIEL] = dict(temps_partiel)
    return bilan


def _dans_les_bornes(ev: dict[str, Any], bornes: tuple[date, date] | None) -> bool:
    if bornes is None:
        return True
    brut = ev.get("date_complete")
    try:
        d = date.fromisoformat(str(brut)[:10]) if brut else None
    except ValueError:
        d = None
    return d is not None and bornes[0] <= d <= bornes[1]


def compteur_reporte_du_mois(
    employee_id: str,
    year: int,
    month: int,
    settings: ModulationSettings,
    bilan: dict[str, Any],
    *,
    heures_declarees: tuple[float, float] | None,
    complementaires_declarees: tuple[float, float] | None = None,
) -> tuple[Any, float | None]:
    """Le compteur de modulation reporté du mois et son plafond : solde d'avant
    (mouvements hors paie du mois), heures du bilan des semaines, plafond du
    salarié. Lecture seule : le bulletin l'écrit ensuite, l'écran d'avant paie
    s'en sert pour dire ce qui sera payé (une seule fonction pour les deux).

    Temps partiel : les heures payées portent leur nom, heures complémentaires à
    10 % puis 25 % (`domain/heures_complementaires.py`). Des heures sup saisies à
    la main sont payées telles quelles et le compteur garde le reste ; des heures
    complémentaires saisies (`complementaires_declarees`) ne remplacent qu'elles :
    les heures sup que le compteur devait payer le restent (la carte « Heures du
    mois » d'un temps partiel ne montre que les complémentaires)."""
    from app.modules.modulation.domain.compteur_reporte import (
        compteur_du_mois,
        fin_de_periode_de_modulation,
        solde_avant_la_paie_du_mois,
    )

    solde_avant = solde_avant_la_paie_du_mois(
        repo.list_movements_for_employee(employee_id), year, month
    )
    # Au départ du salarié, plus rien à garder : tout le solde positif est payé.
    # Salarié réglé « toujours au compteur » : tout y reste, sans plafond (la
    # « récup » de Quadra, sans paiement au-delà de 14 h).
    plafond: float | None
    if bilan.get("sortie"):
        plafond = 0.0
    elif repo.get_hs_routing_override(employee_id) == "account_all":
        plafond = None
    else:
        plafond = float(settings.max_account_balance_hours or 0.0)

    def compteur_du(paye_impose: tuple[float, float] | None) -> Any:
        return compteur_du_mois(
            solde_avant,
            float(bilan.get("heures_25") or 0.0),
            float(bilan.get("heures_50") or 0.0),
            plafond,
            paye_impose=paye_impose,
            semaines=list(bilan.get("semaines") or []),
            # Au départ, le plafond à 0 paie déjà tout : la fin de période n'y change rien.
            fin_de_periode=fin_de_periode_de_modulation(year, month, settings),
        )

    temps_partiel = bilan.get("temps_partiel")
    if temps_partiel is None:
        return compteur_du(heures_declarees), plafond
    return (
        _au_nom_des_heures_complementaires(
            compteur_du,
            employee_id,
            (year, month),
            settings,
            temps_partiel,
            heures_declarees=heures_declarees,
            complementaires_declarees=complementaires_declarees,
        ),
        plafond,
    )


def _au_nom_des_heures_complementaires(
    compteur_du: Callable[[tuple[float, float] | None], Any],
    employee_id: str,
    mois: tuple[int, int],
    settings: ModulationSettings,
    temps_partiel: Mapping[str, Any],
    *,
    heures_declarees: tuple[float, float] | None,
    complementaires_declarees: tuple[float, float] | None,
) -> Any:
    """Le compteur d'un temps partiel, ses heures payées partagées entre heures
    sup et heures complémentaires ; `temps_partiel` garde de quoi le refaire.
    `compteur_du` : le compteur du mois, d'office ou pour des heures imposées."""
    from app.modules.modulation.domain.heures_complementaires import (
        CLE_TEMPS_PARTIEL,
        SAISIES_COMPLEMENTAIRES,
        SAISIES_TOUTES,
        mois_de_la_periode,
        partager_les_heures_payees,
    )

    d_office = compteur_du(None)
    periode = mois_de_la_periode(*mois, settings)
    compte = {
        "regimes": dict(temps_partiel.get("regimes") or {}),
        "dixiemes": {
            cle: heures
            for cle, heures in (temps_partiel.get("dixiemes") or {}).items()
            if cle in periode
        },
        "periode": min(periode),
        **{
            cle: temps_partiel.get(cle)
            for cle in ("en_cours", "entree", "dernier_dixieme")
            if temps_partiel.get(cle) is not None
        },
    }
    partage = partager_les_heures_payees(
        {
            "solde_avant": d_office.solde_avant,
            "heures_du_mois": d_office.heures_du_mois,
            "paye_25": d_office.paye_25,
            "paye_50": d_office.paye_50,
            "semaines": d_office.semaines,
            CLE_TEMPS_PARTIEL: compte,
        },
        mois,
        repo.list_compteurs_des_bulletins(employee_id),
    )
    compte.update(
        {
            "dixieme": partage.dixieme,
            "deja_a_10": partage.deja_a_10,
            "deja_payees": partage.deja_payees,
            "mois_lus": partage.mois_lus,
        }
    )
    if heures_declarees is None and complementaires_declarees is None:
        return replace(
            d_office,
            paye_25=partage.heures_sup_25,
            paye_50=partage.heures_sup_50,
            complementaires_10=partage.complementaires_10,
            complementaires_25=partage.complementaires_25,
            temps_partiel=compte,
        )
    a_10, a_25 = complementaires_declarees or (0.0, 0.0)
    if heures_declarees is not None:
        sup = heures_declarees
        compte["saisies"] = SAISIES_TOUTES
    else:
        sup = (partage.heures_sup_25, partage.heures_sup_50)
        compte["saisies"] = SAISIES_COMPLEMENTAIRES
        compte["d_office"] = [d_office.paye_25, d_office.paye_50]
    compteur = compteur_du((sup[0] + a_10 + a_25, sup[1]))
    return replace(
        compteur,
        paye_25=round(compteur.paye_25 - a_10 - a_25, 2),
        complementaires_10=round(a_10, 2),
        complementaires_25=round(a_25, 2),
        temps_partiel=compte,
    )


def _appliquer_le_compteur_reporte(
    company_id: str,
    employee_id: str,
    year: int,
    month: int,
    calendrier_etendu: list[dict[str, Any]],
    settings: ModulationSettings,
    bilan: dict[str, Any] | None,
    *,
    persister: bool,
    bornes_variables: tuple[date, date] | None,
    heures_declarees: tuple[float, float] | None,
    complementaires_declarees: tuple[float, float] | None = None,
) -> tuple[list[dict[str, Any]], list[str], ModulationPayrollResult]:
    """Compteur de modulation reporté (`domain/compteur_reporte.py`).

    Les heures sup (ou complémentaires, temps partiel) du planning et les
    manques de la semaine sortent du calendrier de la fenêtre : le compteur
    les porte, heure pour heure. Ce qui
    dépasse le plafond est payé, par les saisies du mois (heures sup à 25 % et
    50 % ; heures complémentaires à 10 % et 25 % pour un temps partiel). Un seul
    mouvement de paie par mois : la variation du compteur (crédit, ou
    ajustement s'il baisse). Les repos de modulation pris ne se débitent pas :
    ils sont déjà un écart négatif de leur semaine."""
    if bilan is None:
        # Pas de bilan (hors de ce mode) : rien au compteur, rien ne change.
        return calendrier_etendu, [], ModulationPayrollResult(regle=REGLE_COMPTEUR_REPORTE)
    if bilan.get("non_lu"):
        from app.modules.payroll.engine.lectures import LectureIndispensable

        raise LectureIndispensable(
            "Le compteur de modulation n'a pas pu être lu : réessayez dans un instant."
        )

    compteur, plafond = compteur_reporte_du_mois(
        employee_id,
        year,
        month,
        settings,
        bilan,
        heures_declarees=heures_declarees,
        complementaires_declarees=complementaires_declarees,
    )
    semaines = list(bilan.get("semaines") or [])
    calendrier = [
        ev
        for ev in calendrier_etendu
        if not (
            str(ev.get("type") or "") in (*_TYPES_HS, *_TYPES_HC, *_TYPES_MANQUE_DE_LA_SEMAINE)
            and _dans_les_bornes(ev, bornes_variables)
        )
    ]
    detail = {
        "solde_avant": compteur.solde_avant,
        "heures_25": compteur.heures_25,
        "heures_50": compteur.heures_50,
        "heures_du_mois": compteur.heures_du_mois,
        "paye_25": compteur.paye_25,
        "paye_50": compteur.paye_50,
        "solde_apres": compteur.solde_apres,
        "plafond": plafond,
        "semaines": semaines,
        **(
            {"fin_de_periode": True, "manque_efface": compteur.manque_efface}
            if compteur.fin_de_periode
            else {}
        ),
    }
    complementaires = None
    if compteur.temps_partiel is not None:
        # Rien de plus au détail d'un temps plein.
        detail.update(
            {
                "complementaires_10": compteur.complementaires_10,
                "complementaires_25": compteur.complementaires_25,
                "temps_partiel": compteur.temps_partiel,
            }
        )
        a_payer = round(compteur.complementaires_10 + compteur.complementaires_25, 2)
        complementaires = {
            "hc1": compteur.complementaires_10,
            "hc2": compteur.complementaires_25,
            "dixieme": compteur.temps_partiel["dixieme"],
            "payees": round(compteur.temps_partiel["deja_payees"] + a_payer, 2),
        }
    from app.modules.modulation.domain.compteur_reporte import fin_de_periode_de_modulation

    if plafond is None:
        if fin_de_periode_de_modulation(year, month, settings):
            # « Toujours au compteur » : rien n'est payé d'office, l'alerte le dit.
            detail["fin_de_periode"] = True
    elif heures_declarees is not None or (
        compteur.temps_partiel is not None and complementaires_declarees is not None
    ):
        # Des heures saisies à la main ont remplacé le paiement de tout le
        # compteur : ce qui reste n'est ni payé ni effacé, l'alerte le dit.
        if bilan.get("sortie"):
            if compteur.solde_apres > 0:
                detail["reste_a_regler"] = "depart"
        elif compteur.solde_apres and fin_de_periode_de_modulation(year, month, settings):
            detail["reste_a_regler"] = "fin_de_periode"
    movement_ids: list[str] = []
    variation = compteur.mouvement
    if persister and variation != 0:
        row = repo.insert_movement(
            {
                "company_id": company_id,
                "employee_id": employee_id,
                "year": year,
                "month": month,
                "movement_type": "credit_hs" if variation > 0 else "adjustment",
                "hours": variation,
                "status": "validated",
                "source": "payroll_auto",
                "metadata": {"compteur_reporte": detail},
            }
        )
        movement_ids.append(str(row["id"]))
        sync_account_balance_cache(company_id, employee_id, year)
    if persister:
        sync_employee_modulation_counter(
            company_id,
            employee_id,
            year,
            settings=settings,
            period_credited_hours=variation,
            period_paid_hours=compteur.paye,
        )
    return (
        calendrier,
        movement_ids,
        ModulationPayrollResult(
            hs_realisees=compteur.heures_du_mois,
            hs_credited=0.0,
            hs_paid=compteur.paye,
            movement_ids=tuple(movement_ids),
            repos_credite=variation,
            regle=REGLE_COMPTEUR_REPORTE,
            declaration_restante=(compteur.paye_25, compteur.paye_50),
            compteur_reporte=detail,
            complementaires=complementaires,
        ),
    )


def apply_modulation_hour_account_to_calendar(
    company_id: str,
    employee_id: str,
    year: int,
    month: int,
    calendrier_etendu: list[dict[str, Any]],
    *,
    persister: bool = True,
    bornes_variables: tuple[date, date] | None = None,
    majorations: dict[str, float] | None = None,
    heures_declarees: tuple[float, float] | None = None,
    bilan_des_semaines: dict[str, Any] | None = None,
    complementaires_declarees: tuple[float, float] | None = None,
) -> tuple[list[dict[str, Any]], list[str], ModulationPayrollResult]:
    """Met au compteur de récupération les heures sup du mois que la paie ne
    paie pas, à l'équivalent majoré (spec 2026-11-05-heures-de-recuperation).

    - `bornes_variables` : la fenêtre où la paie compte les heures sup ;
    - `majorations` : les taux du barème de la société (25 % / 50 % à défaut) ;
    - `heures_declarees` : heures sup saisies à la main (25 %, 50 %), qui font foi
      sur le planning ; ce qu'il en reste à payer revient dans le résultat ;
    - `complementaires_declarees` : heures complémentaires saisies à la main
      (premier et second palier), lues au compteur de modulation reporté.
    `persister=False` (bac à sable) : même calcul, aucun mouvement écrit.
    La règle des heures sup est celle du salarié s'il en a une (alternants).
    """
    settings = reglages_du_salarie(company_id, employee_id)
    if not settings.hour_account_enabled:
        return calendrier_etendu, [], ModulationPayrollResult()
    from app.modules.modulation.domain.compteur_reporte import est_compteur_reporte

    if est_compteur_reporte(settings):
        return _appliquer_le_compteur_reporte(
            company_id,
            employee_id,
            year,
            month,
            calendrier_etendu,
            settings,
            bilan_des_semaines,
            persister=persister,
            bornes_variables=bornes_variables,
            heures_declarees=heures_declarees,
            complementaires_declarees=complementaires_declarees,
        )
    calendrier_d_origine = calendrier_etendu

    from app.modules.modulation.domain.hour_account_rules import (
        mettre_hs_au_compteur,
        mouvements_hors_paie_du_mois,
        remplacer_hs_par_declaration,
        solde_au,
    )

    if heures_declarees is not None:
        calendrier_etendu = remplacer_hs_par_declaration(
            calendrier_etendu, heures_declarees[0], heures_declarees[1], bornes_variables
        )

    # Le crédit qu'une génération précédente du mois a posé est refait ici :
    # il ne compte ni dans le solde ni dans la franchise (recalcul, bac à sable).
    mouvements = mouvements_hors_paie_du_mois(
        repo.list_movements_for_employee(employee_id), year, month
    )
    solde = solde_au(mouvements, year, month)

    sonde = mettre_hs_au_compteur(
        calendrier_etendu, majorations=majorations, bornes=bornes_variables
    )
    total_hs = round(sonde.heures_sup_au_compteur, 2)
    if total_hs <= 0:
        if settings.hs_routing_policy == "pay_all":
            return (
                calendrier_d_origine,
                [],
                ModulationPayrollResult(hs_realisees=0.0, regle="pay_all"),
            )
        return (
            calendrier_etendu,
            [],
            ModulationPayrollResult(
                hs_realisees=0.0,
                regle=settings.hs_routing_policy,
                declaration_restante=(0.0, 0.0) if heures_declarees is not None else None,
            ),
        )

    policy = settings.hs_routing_policy
    decision = _decision_du_mois(employee_id, year, month)
    plafond = settings.max_account_balance_hours
    if policy == "pay_all" and (
        decision is None or float(decision.get("hours_to_account") or 0) <= 0
    ):
        # La société paie ses heures sup : calendrier et saisies ne bougent pas.
        # Le total sert à l'écran (« Mettre ces heures au compteur »).
        return (
            calendrier_d_origine,
            [],
            ModulationPayrollResult(hs_realisees=total_hs, hs_paid=total_hs, regle=policy),
        )
    if decision is not None:
        # Choix du mois par la RH (« payer ces heures ce mois-ci »), quelle que
        # soit la règle de la société.
        a_payer = max(0.0, total_hs - float(decision.get("hours_to_account") or 0))
    elif policy == "manual":
        # Sans décision, rien ne part au compteur.
        a_payer = total_hs
    elif policy == "franchise":
        split = route_hs_for_period(
            total_hs,
            "franchise",
            float(settings.hs_franchise_hours_per_period or 0),
            0.0,
            solde,
            None,
        )
        a_payer = split.to_pay
    else:  # account_all
        a_payer = 0.0

    mise = mettre_hs_au_compteur(
        calendrier_etendu,
        majorations=majorations,
        bornes=bornes_variables,
        solde=solde,
        plafond=plafond,
        heures_a_payer=a_payer,
    )

    movement_ids: list[str] = []
    if mise.repos_credite > 0 and persister:
        row = repo.insert_movement(
            {
                "company_id": company_id,
                "employee_id": employee_id,
                "year": year,
                "month": month,
                "movement_type": "credit_hs",
                "hours": mise.repos_credite,
                "status": "validated",
                "source": "payroll_auto",
                "metadata": {
                    "hs_realisees": total_hs,
                    "hs_au_compteur": mise.heures_sup_au_compteur,
                    "hs_paid": mise.heures_sup_payees,
                    "heures_par_type": mise.heures_par_type,
                },
            }
        )
        movement_ids.append(str(row["id"]))
        sync_account_balance_cache(company_id, employee_id, year)

    if persister:
        sync_employee_modulation_counter(
            company_id,
            employee_id,
            year,
            settings=settings,
            period_credited_hours=mise.repos_credite,
            period_paid_hours=mise.heures_sup_payees,
        )

    calendrier_final = mise.calendrier
    restante: tuple[float, float] | None = None
    if heures_declarees is not None:
        # Ce qui reste des heures saisies retourne au moteur par la saisie :
        # elles sortent du calendrier, qui ne doit pas les compter en plus.
        def _reste(type_hs: str) -> float:
            return round(
                sum(
                    float(e.get("heures") or 0)
                    for e in calendrier_final
                    if e.get("declaree") and e.get("type") == type_hs
                ),
                2,
            )

        restante = (_reste("travail_hs25"), _reste("travail_hs50"))
        calendrier_final = [e for e in calendrier_final if not e.get("declaree")]

    return (
        calendrier_final,
        movement_ids,
        ModulationPayrollResult(
            hs_realisees=total_hs,
            hs_credited=mise.heures_sup_au_compteur,
            hs_paid=mise.heures_sup_payees,
            movement_ids=tuple(movement_ids),
            repos_credite=mise.repos_credite,
            paye_ce_mois=(
                decision is not None and float(decision.get("hours_to_account") or 0) <= 0
            ),
            au_compteur_ce_mois=(
                decision is not None and float(decision.get("hours_to_account") or 0) > 0
            ),
            regle=policy,
            declaration_restante=restante,
        ),
    )


def etat_recuperation_du_bulletin(
    company_id: str,
    employee_id: str,
    year: int,
    month: int,
    *,
    credit_du_calcul: float | None = None,
) -> dict[str, Any] | None:
    """Le compteur de récupération que le bulletin du mois imprime ; None quand
    la société n'a pas de compteur (rien ne change sur son bulletin).

    `credit_du_calcul` : le crédit du calcul en cours, qui remplace celui d'une
    génération précédente ; None pour lire le compteur tel qu'il est en base."""
    settings = reglages_du_salarie(company_id, employee_id)
    if not settings.hour_account_enabled:
        return None
    from app.modules.modulation.domain.compteur_reporte import (
        est_compteur_reporte,
        mouvements_du_compteur,
    )
    from app.modules.modulation.domain.hour_account_rules import (
        etat_du_mois,
        solde_payable,
    )

    mouvements = repo.list_movements_for_employee(employee_id)
    if est_compteur_reporte(settings):
        # Compteur de modulation : les repos pris sont dans les écarts des
        # semaines, pas des débits ; pas de « droit à repos sous deux mois ».
        mouvements = mouvements_du_compteur(mouvements)
        return {
            **etat_du_mois(
                mouvements,
                year,
                month,
                credit_du_calcul=None if credit_du_calcul is None else float(credit_du_calcul),
            ),
            "payable": solde_payable(mouvements, year, month),
            "modulation": True,
        }
    if settings.hs_routing_policy == "pay_all" and not mouvements and not credit_du_calcul:
        # Société qui paie ses heures sup, salarié sans compteur : rien à imprimer.
        # S'il a un solde (reprise de Quadra, société repassée en « payées »), il
        # reste dû et visible.
        return None
    return {
        **etat_du_mois(
            mouvements,
            year,
            month,
            credit_du_calcul=None if credit_du_calcul is None else float(credit_du_calcul),
        ),
        "payable": solde_payable(mouvements, year, month),
    }


def apply_modulation_to_payroll_events(
    payroll_events: list[dict[str, Any]],
    hours_to_defer: float,
) -> tuple[list[dict[str, Any]], float]:
    """Réduit les HS dans les événements de paie (analyse calendrier)."""
    from app.modules.modulation.domain.hour_account_rules import reduce_payroll_hs_events

    return reduce_payroll_hs_events(payroll_events, hours_to_defer)


def enrich_payroll_events_metadata(
    payroll_events_json: dict[str, Any],
    events_list: list[dict[str, Any]],
    modulation_result: ModulationPayrollResult | None = None,
) -> dict[str, Any]:
    """Ajoute hs_realisees_mois et champs compte modulation aux payroll_events."""
    out = dict(payroll_events_json)
    out["hs_realisees_mois"] = sum_hs_from_payroll_events(events_list)
    if modulation_result:
        out["modulation_account_credited_hours"] = modulation_result.hs_credited
        out["modulation_account_paid_hs_hours"] = modulation_result.hs_paid
    return out


def finalize_modulation_payroll_application(
    movement_ids: list[str],
    *,
    employee_id: str | None = None,
    year: int | None = None,
    month: int | None = None,
) -> None:
    repo.mark_movements_applied_payroll(movement_ids)
    if employee_id and year and month:
        from app.modules.modulation.infrastructure import overtime_routing_repository as otr_repo

        otr_repo.mark_applied_payroll(employee_id, year, month)


def defaire_credits_de_paie(employee_id: str, year: int, month: int) -> int:
    """Avant de recalculer le bulletin du mois, ou en le supprimant : retire les
    heures sup qu'il a créditées au compte et rouvre la décision de routage.

    Sans cela, le recalcul comptait ce crédit dans la franchise déjà consommée
    et dans le solde : les heures étaient créditées et payées, ou créditées deux
    fois ; et une décision « appliquée » n'étant plus « validée », toutes les
    heures sup étaient payées.
    """
    from app.modules.modulation.infrastructure import overtime_routing_repository as otr_repo

    retires = repo.supprimer_credits_de_paie(employee_id, year, month)
    otr_repo.rouvrir_decision(employee_id, year, month)
    if retires:
        sync_employee_modulation_counter(str(retires[0]["company_id"]), employee_id, year)
    return len(retires)


def compute_pay_smoothing_gain(
    company_id: str,
    year: int,
    month: int,
    hourly_rate: float,
) -> float:
    from app.modules.modulation.domain.pay_smoothing_rules import (
        compute_smoothing_gain_for_month,
    )

    settings = repo.get_modulation_settings(company_id)
    return compute_smoothing_gain_for_month(settings, year, month, hourly_rate)


def week_config_from_template(day_configs: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Convertit day_configs DB en WeekConfig apply-model."""
    day_keys = [
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
    ]
    # Un jour absent du modèle (case laissée vide) vaut 0 h : jamais 8 h par
    # défaut (retour du 10/11/2026, modèle à 6 h/semaine posé à 8 h/jour).
    default_weekend = {"type": "weekend", "hours": 0.0}
    week: dict[str, Any] = {k: dict(default_weekend) for k in day_keys}
    for cfg in day_configs or []:
        day_num = int(cfg.get("day") or 0)
        if 1 <= day_num <= 7:
            key = day_keys[day_num - 1]
            hours = float(cfg.get("hours") or 0)
            day_type = str(cfg.get("type") or "travail")
            if day_type == "repos" or hours <= 0:
                week[key] = {"type": "weekend", "hours": 0.0}
            else:
                week[key] = {"type": "travail", "hours": hours}
    return week
