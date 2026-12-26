"""
Requêtes et assemblage de contexte pour les simulations de paie (sans accès HTTP).
"""

from __future__ import annotations

import contextvars
import json
import threading
from datetime import date, datetime
from typing import Any, Dict, List, Optional
from uuid import UUID
from zoneinfo import ZoneInfo

from app.core.logging import get_logger
from app.shared.domain.effectif_seuils import effectif_retenu
from app.modules.collective_agreements.application.idcc_resolution import (
    build_convention_collective_payload,
    company_code_postal,
    get_idcc_for_agreement,
    resolve_minimum_salary_value,
)
from app.modules.payroll.application import simulation_commands
from app.modules.payroll.engine.baremes_loader import (
    assembler_baremes,
    baremes_de_l_annee,
    ensure_config_data,
)
from app.modules.payroll.infrastructure import simulation_repository

logger = get_logger("modules.payroll.application.simulation_queries")


def parse_json_dict(value: Any) -> Dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def load_baremes() -> Dict[str, Any]:
    rows = simulation_repository.fetch_active_payroll_config_rows()
    db_baremes = {
        r["config_key"]: ensure_config_data(r.get("config_data")) for r in rows
    }
    conventions = simulation_repository.fetch_convention_collective_rules()
    return assembler_baremes(db_baremes, conventions)


def load_company(company_id: str) -> Dict[str, Any]:
    row = simulation_repository.fetch_company_row(company_id)
    if not row:
        raise LookupError("Entreprise introuvable.")
    return row


def load_employee(employee_id: str, company_id: str) -> Dict[str, Any]:
    row = simulation_repository.fetch_employee_row(employee_id)
    if not row:
        raise LookupError("Employé introuvable.")
    if str(row.get("company_id") or "") != str(company_id):
        raise LookupError("Employé introuvable.")
    return row


def load_simulation(simulation_id: str, company_id: str) -> Dict[str, Any]:
    # Un identifiant qui n'est pas un UUID ne désigne aucune simulation : la
    # base refuserait la requête (22P02) et l'API répondrait 500.
    try:
        UUID(str(simulation_id))
    except ValueError:
        raise LookupError("Simulation introuvable.") from None
    row = simulation_repository.fetch_simulation_row(simulation_id, company_id)
    if not row:
        raise LookupError("Simulation introuvable.")
    return row


def _apply_cc_minimum_override(
    scenario_data: Dict[str, Any],
    *,
    company: Dict[str, Any],
    employee: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if not scenario_data.get("apply_cc_minimum"):
        return scenario_data
    agreement_id: Optional[str] = None
    classification: Dict[str, Any] = {}
    if employee:
        agreement_id = employee.get("collective_agreement_id")
        classification = parse_json_dict(employee.get("classification_conventionnelle"))
    manual_params = scenario_data.get("manual_params")
    if isinstance(manual_params, dict):
        agreement_id = agreement_id or manual_params.get("collective_agreement_id")
        if not classification:
            raw = manual_params.get("classification_conventionnelle")
            classification = (
                raw if isinstance(raw, dict) else parse_json_dict(raw)
            )
    if not agreement_id:
        return scenario_data
    minimum = resolve_minimum_salary_value(
        str(agreement_id),
        classification,
        code_postal=company_code_postal(company),
    )
    if minimum is None:
        return scenario_data
    updated = dict(scenario_data)
    updated["salaire_base_override"] = minimum
    return updated


def employee_to_payroll_payload(
    employee: Dict[str, Any],
    company: Dict[str, Any],
    jours_anciennete_neutralises: int = 0,
) -> Dict[str, Any]:
    salaire_de_base = employee.get("salaire_de_base")
    salaire_base = 0.0
    if isinstance(salaire_de_base, dict):
        salaire_base = float(salaire_de_base.get("valeur") or 0)
    specificites = employee.get("specificites_paie")
    if not isinstance(specificites, dict):
        specificites = parse_json_dict(specificites)
    hire_date = employee.get("hire_date") or ""
    from app.shared.seniority_reference import (
        resolve_date_anciennete_prime,
        resolve_seniority_reference_date,
    )

    seniority_ref = resolve_seniority_reference_date(employee) or ""
    date_anciennete_prime = resolve_date_anciennete_prime(employee) or hire_date
    return {
        "id": employee.get("id"),
        "first_name": employee.get("first_name") or "",
        "last_name": employee.get("last_name") or "",
        "statut": employee.get("statut") or "Non-cadre",
        "duree_hebdomadaire": float(employee.get("duree_hebdomadaire") or 35),
        "salaire_base": salaire_base,
        "taux_prelevement_source": float(employee.get("taux_prelevement_source") or 0),
        "job_title": employee.get("job_title") or "",
        "emploi": employee.get("job_title") or "",
        "hire_date": hire_date,
        "seniority_reference_date": seniority_ref or None,
        "date_entree": date_anciennete_prime,
        "type_contrat": employee.get("contract_type") or "",
        "date_conclusion_contrat": employee.get("date_conclusion_contrat") or "",
        "date_debut_execution": employee.get("date_debut_execution") or "",
        "date_naissance": employee.get("date_naissance") or "",
        "classification_conventionnelle": parse_json_dict(
            employee.get("classification_conventionnelle")
        ),
        "convention_collective": build_convention_collective_payload(
            employee, company
        ),
        "collective_agreement_id": employee.get("collective_agreement_id"),
        "maintien_regime_apprenti": bool(
            specificites.get("maintien_regime_apprenti", False)
        ),
        # Congé parental à temps plein, compté pour moitié (L1225-54) : posé au
        # bloc contrat comme par le générateur, lu par le même calcul.
        "jours_anciennete_neutralises": int(jours_anciennete_neutralises or 0),
    }


def manual_employee_payload(
    options: Dict[str, Any],
    company: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    manual_params = options.get("manual_params") if isinstance(options, dict) else {}
    if not isinstance(manual_params, dict):
        manual_params = {}
    classification = manual_params.get("classification_conventionnelle")
    if isinstance(classification, dict):
        classification_dict = classification
    else:
        classification_dict = parse_json_dict(classification)

    agreement_id = manual_params.get("collective_agreement_id")
    idcc = manual_params.get("idcc")
    if not idcc and agreement_id:
        idcc = get_idcc_for_agreement(str(agreement_id))

    convention_collective: Dict[str, Any] = {}
    if idcc:
        libelle = manual_params.get("convention_libelle") or ""
        if not libelle and company:
            libelle = (
                company.get("collective_agreement")
                or company.get("collective_agreement_name")
                or ""
            )
        convention_collective = {"idcc": str(idcc), "libelle": str(libelle).strip()}
    elif company:
        convention_collective = build_convention_collective_payload({}, company)

    hire_date = (
        manual_params.get("date_entree")
        or manual_params.get("hire_date")
        or ""
    )

    return {
        "id": "manual",
        "first_name": "Simulation",
        "last_name": "Manuelle",
        "statut": manual_params.get("statut") or "Non-cadre",
        "duree_hebdomadaire": float(manual_params.get("duree_hebdomadaire") or 35),
        "salaire_base": float(
            options.get("salaire_base_override")
            or manual_params.get("salaire_base")
            or 0
        ),
        "taux_prelevement_source": float(
            manual_params.get("taux_prelevement_source") or 0
        ),
        "type_contrat": manual_params.get("type_contrat")
        or manual_params.get("contract_type")
        or "",
        "date_conclusion_contrat": manual_params.get("date_conclusion_contrat") or "",
        "date_debut_execution": manual_params.get("date_debut_execution") or "",
        "date_naissance": manual_params.get("date_naissance") or "",
        "date_entree": hire_date,
        "hire_date": hire_date,
        "classification_conventionnelle": classification_dict,
        "convention_collective": convention_collective,
        "collective_agreement_id": agreement_id,
        "maintien_regime_apprenti": bool(
            manual_params.get("maintien_regime_apprenti", False)
        ),
    }


def company_to_payroll_payload(
    company: Dict[str, Any], annee: int | None = None
) -> Dict[str, Any]:
    cp = company_code_postal(company) or ""
    ville = company.get("adresse_ville") or ""
    if not ville:
        address = company.get("address") or company.get("headquarters_address")
        if isinstance(address, dict):
            ville = address.get("ville") or ""
    return {
        "identification": {
            "raison_sociale": company.get("name") or company.get("legal_name") or "",
            "siret": str(company.get("siret") or ""),
            "adresse": {
                "code_postal": cp,
                "ville": ville,
            },
        },
        "adresse_code_postal": cp,
        "parametres_paie": {
            "effectif": effectif_retenu(company, annee or date.today().year).valeur,
            "idcc": company.get("idcc") or "",
            # Les taux spécifiques vivent en colonnes à plat sur `companies`
            # (taux_at_mp, taux_vm, taux_fnal) : il n'existe pas de colonne
            # `taux_specifiques`. On reconstruit le dict attendu par le moteur
            # (cf. calcul_cotisations : parametres_paie.taux_specifiques.taux_at_mp).
            "taux_specifiques": (company.get("taux_specifiques") or {})
            or {
                "taux_at_mp": company.get("taux_at_mp"),
                "taux_vm": company.get("taux_vm"),
                "taux_fnal": company.get("taux_fnal"),
            },
            # Les réglages de la prime d'ancienneté, comme au bulletin : la valeur du point
            # saisie par la société (Nord, Seine-Maritime, territoire inconnu).
            "prime_anciennete": (
                ((company.get("settings") or {}).get("parametres_paie") or {}).get("prime_anciennete")
                or None
            ),
        },
    }


def _jours_neutralises(
    employee: Dict[str, Any], month: Optional[int] = None, year: Optional[int] = None
) -> int:
    """Jours d'ancienneté que les congés parentaux validés ne donnent pas, au
    dernier jour du mois simulé (à défaut, du mois en cours). Une lecture
    impossible ne bloque pas la simulation : elle compte alors sans neutralisation."""
    import calendar as _calendar

    from app.shared.seniority_reference import depart_de_l_anciennete
    from app.shared.infrastructure.conge_parental import jours_neutralises_du_salarie

    aujourd_hui = date.today()
    annee, mois = year or aujourd_hui.year, month or aujourd_hui.month
    try:
        return jours_neutralises_du_salarie(
            employee.get("id"),
            date(annee, mois, _calendar.monthrange(annee, mois)[1]),
            None,
            depart_de_l_anciennete(employee),
        )
    except Exception:  # noqa: BLE001 — la simulation continue, sans neutralisation
        logger.exception("Congés parentaux illisibles pour la simulation de %s", employee.get("id"))
        return 0


def resolve_employee_payload(
    company_id: str,
    employee_id: Optional[str],
    options_or_scenario: Dict[str, Any],
    month: Optional[int] = None,
    year: Optional[int] = None,
) -> Dict[str, Any]:
    company = load_company(company_id)
    if employee_id:
        employee = load_employee(employee_id, company_id)
        return employee_to_payroll_payload(
            employee, company, _jours_neutralises(employee, month, year)
        )
    return manual_employee_payload(options_or_scenario, company)


def run_reverse_calculation_for_company(
    company_id: str,
    employee_id: Optional[str],
    net_target: float,
    net_type: str,
    options: Dict[str, Any],
    month: Optional[int] = None,
    year: Optional[int] = None,
    mode: str = "bulletin_entier",
    prime_soumise_a_cotisations: bool = True,
    prime_soumise_a_impot: bool = True,
) -> Dict[str, Any]:
    """Calcul inverse sur la période choisie à l'écran (à défaut, le mois en cours).

    `mode="bulletin_entier"` (onglet « Calcul Inverse ») : le brut d'un bulletin
    dont le net vaut la cible. `mode="prime"` (fenêtre des primes) : le brut
    d'une prime qui ajoute la cible au net à payer du bulletin du mois du
    salarié (voir `prime_nette`).
    """
    if not month or not year:
        maintenant = datetime.now(ZoneInfo("Europe/Paris"))
        month, year = month or maintenant.month, year or maintenant.year
    if mode == "prime":
        return brut_d_une_prime_du_salarie(
            company_id=company_id,
            employee_id=employee_id,
            net_voulu=net_target,
            month=month,
            year=year,
            soumise_a_cotisations=prime_soumise_a_cotisations,
            soumise_a_impot=prime_soumise_a_impot,
        )
    company = load_company(company_id)
    baremes = baremes_de_l_annee(load_baremes(), year)
    options = _apply_cc_minimum_override(
        options or {},
        company=company,
        employee=load_employee(employee_id, company_id) if employee_id else None,
    )
    employee_payload = resolve_employee_payload(
        company_id, employee_id, options or {}, month, year
    )
    return simulation_commands.run_reverse_calculation(
        employee_data=employee_payload,
        company_data=company_to_payroll_payload(company, year),
        baremes=baremes,
        calendrier={},
        saisies={},
        net_target=net_target,
        net_type=net_type,
        options=options or {},
        month=month,
        year=year,
    )


#: Libellé de la prime essayée en bac à sable (jamais enregistrée).
LIBELLE_PRIME_ESSAYEE = "Prime (calcul du brut)"


def brut_d_une_prime_du_salarie(
    *,
    company_id: str,
    employee_id: Optional[str],
    net_voulu: float,
    month: int,
    year: int,
    soumise_a_cotisations: bool = True,
    soumise_a_impot: bool = True,
) -> Dict[str, Any]:
    """Le brut d'une prime qui ajoute `net_voulu` au net à payer du mois.

    Chaque essai est le bulletin du mois du salarié calculé en bac à sable,
    avec ses saisies du mois, plus la prime essayée en mémoire, et les cumuls
    du mois d'avant lus en base. Toute la recherche se fait en lecture seule
    (lot 31) : la base est lue au premier bulletin, les essais suivants se
    calculent en mémoire sur les mêmes données, et rien n'est écrit.
    """
    if not employee_id:
        raise ValueError(
            "Choisissez un salarié : le brut d'une prime se calcule sur son bulletin du mois."
        )
    from app.core.lecture_seule import lecture_seule
    from app.modules.payroll.application.prime_nette import chercher_brut_de_prime
    from app.modules.payslips.infrastructure.providers import payslip_generator_provider

    mois_avant, annee_avant = (month - 1, year) if month > 1 else (12, year - 1)

    def bulletin_avec_prime(montant: float) -> Dict[str, Any]:
        saisies = ()
        if montant:
            saisies = (
                {
                    "employee_id": employee_id,
                    "year": year,
                    "month": month,
                    "name": LIBELLE_PRIME_ESSAYEE,
                    "amount": round(float(montant), 2),
                    "sur_le_net": False,
                    "is_socially_taxed": bool(soumise_a_cotisations),
                    "is_taxable": bool(soumise_a_impot),
                },
            )
        resultat = payslip_generator_provider.generate_en_bac_a_sable(
            employee_id, year, month, cumuls, saisies_en_plus=saisies
        )
        return (resultat or {}).get("payslip_data") or {}

    with lecture_seule():
        load_employee(employee_id, company_id)  # le salarié est bien de la société active
        prechargement = _precharger_le_bulletin_du_mois(employee_id, year, month)
        try:
            cumuls = simulation_repository.fetch_cumuls_du_mois(
                employee_id, annee_avant, mois_avant
            )
            resultat = chercher_brut_de_prime(
                net_voulu,
                bulletin_avec_prime,
                soumise_a_cotisations=soumise_a_cotisations,
                soumise_a_impot=soumise_a_impot,
            )
        finally:
            # Rien ne survit au bloc ; d'ordinaire, ces fils ont fini bien avant.
            for fil in prechargement:
                fil.join(timeout=ATTENTE_DU_PRECHARGEMENT_S)
    return {**resultat, "month": month, "year": year}


#: Au plus, l'attente d'un fil de préchargement après la recherche.
ATTENTE_DU_PRECHARGEMENT_S = 5.0


def _precharger_le_bulletin_du_mois(
    employee_id: str, year: int, month: int
) -> list[threading.Thread]:
    """Lance, en parallèle du premier bulletin, des lectures qui ne dépendent
    pas du calcul : les soldes de congés du pied de page (une quinzaine de
    lectures) et les barèmes (dont les 4 Mo de `payroll_config`).

    Chaque fil lit dans la même lecture seule (`copy_context`) : le premier
    bulletin retrouve ces réponses en mémoire au lieu de les attendre l'une
    après l'autre. Un échec ne change rien au calcul, qui relit alors.
    """
    from app.core.database import get_supabase_admin_client
    from app.modules.absences.application import queries as absences
    from app.modules.payroll.engine import baremes_loader

    def soldes_de_conges() -> None:
        absences.get_absence_balances_for_payslip(employee_id, year, month)

    def baremes() -> None:
        client = get_supabase_admin_client()
        baremes_loader.charger_db_baremes(client)
        baremes_loader.charger_conventions_collectives(client)

    fils = []
    for lire in (soldes_de_conges, baremes):
        fil = threading.Thread(
            target=contextvars.copy_context().run,
            args=(_lire_sans_bloquer, lire),
            name="prechargement-bulletin",
            daemon=True,
        )
        fil.start()
        fils.append(fil)
    return fils


def _lire_sans_bloquer(lire) -> None:
    try:
        lire()
    except Exception:  # noqa: BLE001 — le calcul relira ce qui manque
        logger.debug("Préchargement du bulletin incomplet", exc_info=True)


#: Type d'une simulation de bulletin, tel que la contrainte
#: `simulations_simulation_type_check` l'accepte ('reverse_calculation',
#: 'payslip_simulation'). Le code écrivait 'payslip' : chaque « Générer le
#: bulletin » finissait en erreur 500 (vidéo G, 11/10/2026).
TYPE_SIMULATION_BULLETIN = "payslip_simulation"


def nom_de_simulation(nom: Optional[str], maintenant: datetime) -> str:
    """« Simulation salarié du 11/10/2026 à 19:42:05 » : la table refuse deux
    simulations de même nom pour le même salarié et le même mois
    (`unique_simulation_name`)."""
    base = (nom or "").strip() or "Simulation"
    return f"{base} du {maintenant:%d/%m/%Y} à {maintenant:%H:%M:%S}"


def _nom_deja_pris(exc: Exception) -> bool:
    texte = str(exc)
    return "unique_simulation_name" in texte or "23505" in texte


def _inserer_simulation(ligne: Dict[str, Any]) -> Optional[str]:
    """Insère la simulation ; un nom déjà pris (deux clics la même seconde)
    reçoit un numéro, « … (2) »."""
    base = ligne["scenario_name"]
    for numero in range(2, 12):
        try:
            return simulation_repository.insert_simulation_row(ligne)
        except Exception as exc:  # noqa: BLE001 — seule la contrainte de nom se rattrape
            if not _nom_deja_pris(exc):
                raise
            ligne = {**ligne, "scenario_name": f"{base} ({numero})"}
    return simulation_repository.insert_simulation_row(ligne)


def create_payslip_simulation_record(
    company_id: str,
    created_by: str,
    employee_id: Optional[str],
    month: int,
    year: int,
    scenario_name: Optional[str],
    scenario_data: Dict[str, Any],
    prefill_from_real: bool,
) -> Dict[str, Any]:
    company = load_company(company_id)
    employee = load_employee(employee_id, company_id) if employee_id else None
    scenario_data = _apply_cc_minimum_override(
        scenario_data or {},
        company=company,
        employee=employee,
    )
    baremes = baremes_de_l_annee(load_baremes(), year)
    employee_payload = (
        employee_to_payroll_payload(employee, company, _jours_neutralises(employee, month, year))
        if employee
        else manual_employee_payload(scenario_data or {}, company)
    )
    simulation = simulation_commands.creer_simulation_bulletin(
        employee_data=employee_payload,
        company_data=company_to_payroll_payload(company, year),
        baremes=baremes,
        month=month,
        year=year,
        scenario_data=scenario_data or {},
        prefill_from_real=prefill_from_real,
    )
    payslip_data = simulation.get("payslip_data", {})
    sim_id = _inserer_simulation(
        {
            "company_id": company_id,
            "employee_id": employee_id,
            "month": month,
            "year": year,
            "simulation_type": TYPE_SIMULATION_BULLETIN,
            "scenario_name": nom_de_simulation(scenario_name, datetime.now(ZoneInfo("Europe/Paris"))),
            "scenario_data": scenario_data or {},
            "payslip_data": payslip_data,
            "created_by": created_by,
        }
    )
    if not sim_id:
        raise RuntimeError("Simulation non sauvegardée.")
    return {
        "simulation_id": sim_id,
        "payslip_data": payslip_data,
        "pdf_url": f"/api/simulation/{sim_id}/pdf",
    }


def list_employee_simulations(
    company_id: str,
    employee_id: str,
    month: Optional[int] = None,
    year: Optional[int] = None,
) -> List[Dict[str, Any]]:
    rows = simulation_repository.list_simulation_rows(
        company_id, employee_id, month=month, year=year
    )
    return [
        {
            "id": r.get("id"),
            "employee_id": r.get("employee_id"),
            "month": r.get("month"),
            "year": r.get("year"),
            "simulation_type": r.get("simulation_type"),
            "scenario_name": r.get("scenario_name"),
            "net_a_payer": (r.get("payslip_data") or {}).get("net_a_payer"),
            "created_at": r.get("created_at"),
        }
        for r in rows
    ]


def get_simulation_detail(simulation_id: str, company_id: str) -> Dict[str, Any]:
    row = load_simulation(simulation_id, company_id)
    return {
        "id": row.get("id"),
        "employee_id": row.get("employee_id"),
        "company_id": row.get("company_id"),
        "month": row.get("month"),
        "year": row.get("year"),
        "simulation_type": row.get("simulation_type"),
        "scenario_name": row.get("scenario_name"),
        "scenario_data": row.get("scenario_data") or {},
        "payslip_data": row.get("payslip_data") or {},
        "created_at": row.get("created_at"),
        "created_by": row.get("created_by"),
        "updated_at": row.get("updated_at"),
    }


def compare_simulation_with_payslip(
    simulation_id: str,
    company_id: str,
    payslip_id: str,
) -> Dict[str, Any]:
    simulation = load_simulation(simulation_id, company_id)
    payslip = simulation_repository.fetch_payslip_row(payslip_id, company_id)
    if not payslip:
        raise LookupError("Bulletin réel introuvable.")
    return simulation_commands.comparer_simulation_reel(
        bulletin_simule=simulation.get("payslip_data") or {},
        bulletin_reel=payslip.get("payslip_data") or {},
    )


def delete_simulation(simulation_id: str, company_id: str) -> Dict[str, bool]:
    load_simulation(simulation_id, company_id)
    simulation_repository.delete_simulation_row(simulation_id, company_id)
    return {"success": True}


def get_predefined_scenarios(company_id: str, employee_id: str) -> Dict[str, Any]:
    company = load_company(company_id)
    employee = load_employee(employee_id, company_id)
    scenarios = simulation_commands.generer_scenarios_predefinis(
        employee_to_payroll_payload(employee, company, _jours_neutralises(employee))
    )
    return {"scenarios": scenarios}


def generate_simulation_pdf(simulation_id: str, company_id: str) -> bytes:
    simulation = load_simulation(simulation_id, company_id)
    generator_cls = simulation_commands.get_simulated_payslip_generator()
    return generator_cls().generate_pdf(simulation.get("payslip_data") or {})


def generate_simulation_html(simulation_id: str, company_id: str) -> str:
    simulation = load_simulation(simulation_id, company_id)
    generator_cls = simulation_commands.get_simulated_payslip_generator()
    return generator_cls().generate_html(simulation.get("payslip_data") or {})
