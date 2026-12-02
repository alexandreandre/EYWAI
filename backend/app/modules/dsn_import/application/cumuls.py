"""Reconstruction des cumuls de paie depuis les DSN importées."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.core.paths import payroll_engine_employee_folder
from app.modules.dsn_import.domain.model import IndividuBlock, ParsedDsnSet
from app.modules.dsn_import.domain.rubriques import (
    ACTIVITE_HEURES_PAR_JOUR,
    ACTIVITE_UNITE_HEURES,
    ACTIVITE_UNITE_JOURS,
    BASE_ASSUJETTIE_BRUT_CODES,
    REDUCTION_GENERALE_COT_CODES,
    REMUNERATION_BRUT_PRIMARY,
    REMUNERATION_HEURES_TYPES,
)

# Bruts DSN stockés avant re-parse : certains salariés ont un montant résiduel (< 700 €)
# au lieu de 0 quand l'extraction a échoué. On bascule en mode « fiable » si plusieurs cas.
RELIABLE_GROSS_MIN = 700.0
LOW_BRUT_PARTIAL_TRIGGER = 4

DSN_EMPLOYER_COTISATION_CODES = frozenset(
    {
        # Assurance chômage, AT/MP, AGS, maladie, allocations, CSA, formation,
        # taxe apprentissage, versement mobilité, dialogue social, etc.
        "040",
        "045",
        "048",
        "049",
        "068",
        "073",
        "074",
        "075",
        "081",
        "100",
        "102",
        "128",
        "129",
        "130",
        "142",
        "146",
        "907",
    }
)

DSN_EMPLOYER_REDUCTION_CODES = frozenset(
    {
        # Réductions / déductions patronales : elles diminuent les charges employeur.
        "018",
        "021",
        "106",
        "114",
    }
)

DSN_EMPLOYEE_OR_MIXED_COTISATION_CODES = frozenset(
    {
        # CSG/CRDS et cotisations non ventilées dans les DSN P26 du dossier Config.
        # Ces montants ne doivent pas être ajoutés tels quels aux charges patronales.
        "002",
        "059",
        "071",
        "072",
        "076",
        "079",
        "093",
        "109",
        "131",
        "132",
    }
)


def _month_totals_has_countable_gross(
    month_totals: Dict[str, Any], *, require_reliable: bool
) -> bool:
    brut = float(month_totals.get("brut") or 0)
    if brut <= 0:
        return False
    if require_reliable and brut < RELIABLE_GROSS_MIN:
        return False
    return True


def _month_from_period(period: Optional[str]) -> Optional[int]:
    if not period or len(period) < 7:
        return None
    try:
        return int(period.split("-")[1])
    except ValueError:
        return None


def _normalize_rem_type(type_code: str) -> str:
    """Normalise le code type rémunération DSN (001 ou '001 - Libellé')."""
    if not type_code:
        return ""
    val = type_code.strip()
    if " - " in val:
        val = val.split(" - ", 1)[0].strip()
    clean = val.replace(" ", "")
    if clean.isdigit():
        return clean.zfill(3)[:3]
    return val


def _looks_like_dsn_date(value: str) -> bool:
    clean = (value or "").replace(" ", "").replace("-", "")
    return len(clean) == 8 and clean.isdigit()


def _remuneration_montant(rem) -> float:
    """Montant d'une ligne rémunération (.013 ou champ parsé)."""
    if rem.montant > 0:
        return rem.montant
    for key, val in (rem.rubriques or {}).items():
        if key.endswith(".013"):
            try:
                return float(str(val).replace(",", ".").replace(" ", ""))
            except ValueError:
                pass
    return 0.0


def _is_brut_remuneration(type_code: str, montant: float) -> bool:
    """Indique si la ligne rémunération contribue au brut (repli legacy / fichiers mal typés)."""
    normalized = _normalize_rem_type(type_code)
    if normalized in REMUNERATION_BRUT_PRIMARY:
        return True
    if montant > 0 and (_looks_like_dsn_date(type_code) or not normalized):
        return True
    return False


def _brut_from_remunerations(rems: List) -> float:
    """Retourne le brut du versement (max des types primaires, sans les cumuler)."""
    by_type: Dict[str, float] = {}
    fallback = 0.0
    for rem in rems:
        montant = _remuneration_montant(rem)
        if montant <= 0:
            continue
        normalized = _normalize_rem_type(rem.type_code)
        if normalized in REMUNERATION_BRUT_PRIMARY:
            by_type[normalized] = max(by_type.get(normalized, 0.0), montant)
        elif _is_brut_remuneration(rem.type_code, montant):
            fallback = max(fallback, montant)
    if by_type:
        return round(max(by_type.values()), 2)
    return round(fallback, 2)


def _heures_from_versement(versement) -> float:
    """Heures déclarées : .012 des rémunérations, repli bloc Activité type 01."""
    from_rems = 0.0
    for rem in versement.remunerations:
        normalized = _normalize_rem_type(rem.type_code)
        if rem.heures > 0 and normalized in REMUNERATION_HEURES_TYPES:
            from_rems += rem.heures
    if from_rems > 0:
        return from_rems

    hour_candidates: List[float] = []
    activites = versement.rubriques.get("activites") if versement.rubriques else None
    if isinstance(activites, list):
        for act in activites:
            if not isinstance(act, dict):
                continue
            act_type = str(act.get("type") or "").split(" - ", 1)[0].strip()
            if act_type not in {"01", "1"}:
                continue
            unite = str(act.get("unite") or "").strip()
            mesure = float(act.get("mesure") or 0.0)
            if mesure <= 0:
                continue
            if unite in ACTIVITE_UNITE_HEURES:
                hour_candidates.append(mesure)
            elif not unite and mesure >= 10:
                # Fréquent en P26 : mesure mensuelle (ex. 151,67) sans rubrique .003
                hour_candidates.append(mesure)
            elif unite in ACTIVITE_UNITE_JOURS:
                hour_candidates.append(mesure * ACTIVITE_HEURES_PAR_JOUR)
            # Unité 40 = jours calendaires plafond SS — non convertis en heures travaillées
    return max(hour_candidates) if hour_candidates else 0.0


def _brut_from_bases(versement) -> float:
    bases = versement.rubriques.get("bases") if versement.rubriques else None
    if not isinstance(bases, dict):
        return 0.0
    for code in sorted(BASE_ASSUJETTIE_BRUT_CODES):
        val = bases.get(code)
        if val and float(val) > 0:
            return round(float(val), 2)
    return 0.0


def _brut_fallback_from_pas_assiette(versement) -> float:
    """Repli prudent : assiette PAS quand la ligne brut 001 est déclarée mais à 0."""
    if versement.montant_soumis_pas <= 0:
        return 0.0
    has_zero_primary = False
    for rem in versement.remunerations:
        normalized = _normalize_rem_type(rem.type_code)
        if normalized not in REMUNERATION_BRUT_PRIMARY:
            continue
        montant = _remuneration_montant(rem)
        if montant <= 0:
            has_zero_primary = True
            break
    if not has_zero_primary:
        return 0.0
    return round(float(versement.montant_soumis_pas), 2)


def _brut_from_versement(versement) -> float:
    ver_brut = _brut_from_remunerations(versement.remunerations)
    if ver_brut <= 0:
        ver_brut = _brut_from_bases(versement)
    if ver_brut <= 0:
        ver_brut = _brut_fallback_from_pas_assiette(versement)
    return ver_brut


def _cotisation_individuelle_amount(cot) -> float:
    """Montant de cotisation déclaré (.004 en norme P22+)."""
    return float(cot.montant_patronal or 0)


def _normalize_dsn_cotisation_code(code: str) -> str:
    raw = str(code or "").strip()
    if " - " in raw:
        raw = raw.split(" - ", 1)[0].strip()
    return raw.zfill(3) if raw.isdigit() else raw


def _classified_individual_cotisations(versement) -> Tuple[float, Dict[str, Any]]:
    employer = 0.0
    detail: Dict[str, Any] = {
        "employer_codes": {},
        "reduction_codes": {},
        "ignored_codes": {},
        "unknown_codes": {},
    }

    def add(bucket: str, code: str, amount: float) -> None:
        by_code = detail[bucket]
        by_code[code] = round(float(by_code.get(code, 0.0)) + amount, 2)

    for cot in versement.cotisations_individuelles:
        amount = _cotisation_individuelle_amount(cot)
        if amount == 0:
            continue
        code = _normalize_dsn_cotisation_code(getattr(cot, "code", ""))
        if code in DSN_EMPLOYER_COTISATION_CODES:
            employer += amount
            add("employer_codes", code, amount)
        elif code in DSN_EMPLOYER_REDUCTION_CODES:
            signed = -abs(amount) if amount > 0 else amount
            employer += signed
            add("reduction_codes", code, signed)
        elif code in DSN_EMPLOYEE_OR_MIXED_COTISATION_CODES:
            add("ignored_codes", code, amount)
        else:
            add("unknown_codes", code or "__empty__", amount)

    return round(employer, 2), detail


def _merge_cotisation_detail(target: Dict[str, Any], source: Dict[str, Any]) -> None:
    for bucket in ("employer_codes", "reduction_codes", "ignored_codes", "unknown_codes"):
        dst = target.setdefault(bucket, {})
        for code, amount in (source.get(bucket) or {}).items():
            dst[code] = round(float(dst.get(code, 0.0)) + float(amount or 0), 2)


def _cotisations_from_versement(
    versement,
) -> Tuple[float, float, Dict[str, Any]]:
    """Retourne (cotisations salariales, cotisations patronales) d'un versement DSN."""
    cot_sal = 0.0
    cot_pat = 0.0
    for cot in versement.cotisations:
        cot_sal += float(cot.montant_salarial or 0)
        cot_pat += float(cot.montant_patronal or 0)
    classified_pat, detail = _classified_individual_cotisations(versement)
    cot_pat += classified_pat
    return cot_sal, cot_pat, detail


def _normalize_employee_charges(
    employee_charges: float, *, brut: float, net_imposable: float
) -> float:
    """Évite les cumuls d'assiettes Cegid pris pour des cotisations salariales."""
    inferred = round(max(brut - net_imposable, 0.0), 2) if brut > net_imposable else 0.0
    if employee_charges <= 0:
        return inferred
    if employee_charges > brut or employee_charges > inferred * 1.5:
        return inferred
    return round(employee_charges, 2)


def extract_monthly_totals(ind: IndividuBlock) -> Dict[str, float]:
    """Extrait brut, net imposable, PAS, heures, cotisations d'un individu."""
    brut = 0.0
    net_imposable = 0.0
    pas = 0.0
    heures = 0.0
    reduction_pat = 0.0
    employee_charges = 0.0
    employer_charges = 0.0
    cotisations_detail: Dict[str, Any] = {
        "employer_codes": {},
        "reduction_codes": {},
        "ignored_codes": {},
        "unknown_codes": {},
    }

    for contrat in ind.contrats:
        for ver in contrat.versements:
            net_imposable += ver.net_fiscal
            pas += ver.pas
            ver_brut = _brut_from_versement(ver)
            brut += ver_brut
            heures += _heures_from_versement(ver)
            ver_cot_sal, ver_cot_pat, ver_cot_detail = _cotisations_from_versement(ver)
            employee_charges += ver_cot_sal
            employer_charges += ver_cot_pat
            _merge_cotisation_detail(cotisations_detail, ver_cot_detail)
            # Réduction générale : blocs S21.G00.81 de la norme (P22 et suivantes),
            # montant en .004, et blocs de l'ancien format.
            for cot in ver.cotisations_individuelles:
                if _normalize_dsn_cotisation_code(cot.code) in REDUCTION_GENERALE_COT_CODES:
                    reduction_pat += abs(_cotisation_individuelle_amount(cot))
            for cot in ver.cotisations:
                if _normalize_dsn_cotisation_code(cot.code) in REDUCTION_GENERALE_COT_CODES:
                    reduction_pat += abs(cot.montant_patronal)

    employee_charges = _normalize_employee_charges(
        employee_charges, brut=brut, net_imposable=net_imposable
    )

    if brut > 0 and net_imposable > brut:
        pas_assiettes = [
            float(ver.montant_soumis_pas or 0)
            for contrat in ind.contrats
            for ver in contrat.versements
            if float(ver.montant_soumis_pas or 0) > 0
        ]
        if pas_assiettes:
            net_imposable = round(min(net_imposable, max(pas_assiettes)), 2)
        if net_imposable > brut:
            if employee_charges > 0:
                net_imposable = round(max(brut - employee_charges, 0.0), 2)
            else:
                net_imposable = round(brut * 0.78, 2)

    return {
        "brut": round(brut, 2),
        "net_imposable": round(net_imposable, 2),
        "pas": round(pas, 2),
        "heures": round(heures, 2),
        "reduction_generale_patronale": round(-reduction_pat, 2) if reduction_pat else 0.0,
        "employee_charges": round(employee_charges, 2),
        "employer_charges": round(employer_charges, 2),
        "employer_charges_source": (
            "dsn_classified" if employer_charges else "missing"
        ),
        "dsn_cotisations_detail": cotisations_detail,
    }


def build_cumuls_for_month(
    previous: Optional[Dict[str, Any]], month_totals: Dict[str, float], month: int
) -> Dict[str, Any]:
    """Construit le fichier cumuls/MM.json cumulé."""
    prev_cumuls = {}
    if previous and isinstance(previous.get("cumuls"), dict):
        prev_cumuls = previous["cumuls"]
    # Cumuls de l'année civile : janvier (ou un mois antérieur au dernier mois
    # chaîné, signe d'une année nouvelle) repart de zéro, comme le moteur.
    prev_month = int(((previous or {}).get("periode") or {}).get("dernier_mois_calcule") or 0)
    if month == 1 or (prev_month and month < prev_month):
        prev_cumuls = {}

    cumuls = {
        "brut_total": round(prev_cumuls.get("brut_total", 0.0) + month_totals["brut"], 2),
        "net_imposable": round(
            prev_cumuls.get("net_imposable", 0.0) + month_totals["net_imposable"], 2
        ),
        "impot_preleve_a_la_source": round(
            prev_cumuls.get("impot_preleve_a_la_source", 0.0) + month_totals["pas"], 2
        ),
        "heures_supplementaires_remunerees": prev_cumuls.get(
            "heures_supplementaires_remunerees", 0.0
        ),
        "heures_remunerees": round(
            prev_cumuls.get("heures_remunerees", 0.0) + month_totals["heures"], 2
        ),
        # Cumul de l'année : celui du mois précédent plus la réduction du mois.
        "reduction_generale_patronale": round(
            float(prev_cumuls.get("reduction_generale_patronale", 0.0) or 0.0)
            + float(month_totals.get("reduction_generale_patronale") or 0.0),
            2,
        ),
    }
    return {"cumuls": cumuls, "periode": {"dernier_mois_calcule": month}}


def enrich_cumul_document_metadata(
    document: Dict[str, Any],
    ind: IndividuBlock,
) -> Dict[str, Any]:
    """Ajoute métadonnées DSN (bases, primes) au document cumuls."""
    bases: Dict[str, float] = {}
    primes: List[Dict[str, Any]] = []
    cotisations_agregees: List[Dict[str, Any]] = []

    for contrat in ind.contrats:
        for ver in contrat.versements:
            ver_bases = ver.rubriques.get("bases")
            if isinstance(ver_bases, dict):
                for code, amount in ver_bases.items():
                    if amount:
                        bases[code] = float(amount)
            for p in ver.primes:
                if p.montant > 0:
                    primes.append(
                        {"code": p.code, "montant": round(p.montant, 2)}
                    )
            for ca in ver.cotisations_agregees:
                if ca.montant or ca.code:
                    cotisations_agregees.append(
                        {
                            "code": ca.code,
                            "base": ca.code_base,
                            "taux": ca.taux,
                            "montant": round(ca.montant, 2),
                        }
                    )

    meta = dict(document.get("dsn_source") or {})
    if bases:
        meta["bases_assujetties"] = bases
    if primes:
        meta["primes"] = primes
    if cotisations_agregees:
        meta["cotisations_agregees"] = cotisations_agregees
    if meta:
        document = {**document, "dsn_source": meta}
    return document


def plan_cumul_items(parsed: ParsedDsnSet) -> List[Dict[str, Any]]:
    """Planifie les items cumuls par salarié et par mois (ordre chronologique)."""
    from app.modules.dsn_import.application.ouverture_dsn import totaux_du_mois

    # Par mois déclaré : `envoi.periode` est la rubrique S10.G00.00.005 (essai ou
    # réel, « 02 » partout) ; le tri ne triait rien et l'ordre du dépôt faisait les
    # cumuls (LEWIS déposé à rebours : septembre cumulé à 2 867 € au lieu de 24 524 €).
    files_sorted = sorted(
        parsed.files,
        key=lambda f: ParsedDsnSet._period_from_file(f) or "",
    )
    # Accumulateur par (siret, nir) -> cumuls courants
    running: Dict[Tuple[str, str], Dict[str, Any]] = {}
    items: List[Dict[str, Any]] = []

    for dsn_file in files_sorted:
        # Un signalement (fin de contrat, arrêt) gardé faute de DSN mensuelle du mois
        # ne porte qu'un salarié : il donne la sortie, pas les cumuls du mois (02/12).
        nature = (dsn_file.declaration.nature or "").strip()
        if nature and nature.zfill(2) != "01":
            continue
        period = ParsedDsnSet._period_from_file(dsn_file)
        month = _month_from_period(period)
        if not month:
            continue
        etabs = ParsedDsnSet._etablissements_from_file(dsn_file)
        for etab in etabs:
            siret = ParsedDsnSet._resolve_etab_siret(etab, dsn_file)
            if not siret:
                continue
            for ind in etab.individus:
                if not ind.identifiant:
                    continue
                key = (siret, ind.identifiant)
                totals = extract_monthly_totals(ind)
                prev = running.get(key)
                cumuls_doc = build_cumuls_for_month(prev, totals, month)
                cumuls_doc = enrich_cumul_document_metadata(cumuls_doc, ind)
                running[key] = cumuls_doc
                items.append(
                    {
                        "item_type": "cumul",
                        "source_ref": f"cumul:{siret}:{ind.identifiant}:{period}",
                        "action": "create",
                        "mapped_payload": {
                            "siret": siret,
                            "nir": ind.nir,
                            "employee_key": ind.identifiant,
                            "period": period,
                            "month": month,
                            "cumuls_document": cumuls_doc,
                            "month_totals": totals,
                            # Ce que le cabinet a déclaré, rubrique par rubrique,
                            # pour la reprise de ses cumuls (ouverture_dsn).
                            "totaux_reprise": {
                                **totaux_du_mois(ind),
                                "type_declaration": (
                                    dsn_file.declaration.type_declaration or ""
                                ).strip(),
                            },
                        },
                        "label": f"Cumuls {period} — {ind.prenom} {ind.nom}".strip(),
                    }
                )
    return items


def build_cumuls_summary(cumul_items: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Agrège les stats de cumuls pour l'écran preview (par période + totaux)."""
    if not cumul_items:
        return {
            "period_count": 0,
            "employee_count": 0,
            "entry_count": 0,
            "by_period": [],
            "totals": {},
        }

    by_period: Dict[str, Dict[str, Any]] = {}
    employees: set = set()

    for it in cumul_items:
        payload = it.get("mapped_payload") or {}
        period = str(payload.get("period") or "")
        if not period:
            continue
        month_totals = payload.get("month_totals") or {}
        emp_key = payload.get("employee_key") or payload.get("nir") or it.get("source_ref")
        employees.add(emp_key)

        bucket = by_period.setdefault(
            period,
            {
                "period": period,
                "employee_count": 0,
                "employees_with_brut": 0,
                "employees_without_brut": 0,
                "brut": 0.0,
                "net_imposable": 0.0,
                "pas": 0.0,
                "heures": 0.0,
                "reduction_generale_patronale": 0.0,
            },
        )
        bucket["employee_count"] += 1
        brut = float(month_totals.get("brut") or 0)
        if brut > 0:
            bucket["employees_with_brut"] += 1
        else:
            bucket["employees_without_brut"] += 1
        bucket["brut"] = round(bucket["brut"] + brut, 2)
        bucket["net_imposable"] = round(
            bucket["net_imposable"] + float(month_totals.get("net_imposable") or 0), 2
        )
        bucket["pas"] = round(bucket["pas"] + float(month_totals.get("pas") or 0), 2)
        bucket["heures"] = round(bucket["heures"] + float(month_totals.get("heures") or 0), 2)
        bucket["reduction_generale_patronale"] = round(
            bucket["reduction_generale_patronale"]
            + float(month_totals.get("reduction_generale_patronale") or 0),
            2,
        )

    periods_sorted = sorted(by_period.keys())
    by_period_list = []
    for period in periods_sorted:
        row = by_period[period]
        ec = row["employee_count"]
        row["avg_brut"] = round(row["brut"] / ec, 2) if ec else 0.0
        by_period_list.append(row)

    totals = {
        "brut": round(sum(r["brut"] for r in by_period_list), 2),
        "net_imposable": round(sum(r["net_imposable"] for r in by_period_list), 2),
        "pas": round(sum(r["pas"] for r in by_period_list), 2),
        "heures": round(sum(r["heures"] for r in by_period_list), 2),
        "reduction_generale_patronale": round(
            sum(r["reduction_generale_patronale"] for r in by_period_list), 2
        ),
    }

    return {
        "period_count": len(by_period_list),
        "employee_count": len(employees),
        "entry_count": len(cumul_items),
        "by_period": by_period_list,
        "totals": totals,
    }


def write_cumuls_file(employee_folder_name: str, month: int, document: Dict[str, Any]) -> Path:
    """Écrit cumuls/MM.json sur disque."""
    folder = payroll_engine_employee_folder(employee_folder_name)
    cumuls_dir = folder / "cumuls"
    cumuls_dir.mkdir(parents=True, exist_ok=True)
    path = cumuls_dir / f"{month:02d}.json"
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def read_cumuls_file(employee_folder_name: str, month: int) -> Optional[Dict[str, Any]]:
    """Lit cumuls/MM.json s'il existe."""
    folder = payroll_engine_employee_folder(employee_folder_name)
    path = folder / "cumuls" / f"{month:02d}.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def delete_cumuls_file(employee_folder_name: str, month: int) -> bool:
    """Supprime cumuls/MM.json s'il existe. Retourne True si un fichier a été supprimé."""
    folder = payroll_engine_employee_folder(employee_folder_name)
    path = folder / "cumuls" / f"{month:02d}.json"
    if not path.is_file():
        return False
    try:
        path.unlink()
        return True
    except OSError:
        return False


def _infer_employer_charges(gross: float, employee_charges: float) -> float:
    """Estime les charges patronales quand la DSN P26 ne les expose pas dans les cumuls."""
    gross = round(float(gross or 0), 2)
    if gross <= 0:
        return 0.0
    sal = round(float(employee_charges or 0), 2)
    if sal > 0:
        return round(max(sal * 1.35, gross * 0.57), 2)
    return round(gross * 0.57, 2)


def aggregate_cumuls_by_company_period(
    cumul_items: List[Dict[str, Any]],
    *,
    resolve_company_id,
) -> Dict[str, Dict[str, Dict[str, Any]]]:
    """
    Agrège les month_totals par (company_id, period).

    resolve_company_id(siret) -> company_id ou None.
    Retourne { company_id: { period: { gross_salary, net_imposable, pas, ... } } }.
    """
    out: Dict[str, Dict[str, Dict[str, Any]]] = {}
    pending: List[Tuple[str, str, Dict[str, Any]]] = []

    for it in cumul_items:
        if it.get("item_type") != "cumul":
            continue
        payload = it.get("mapped_payload") or {}
        siret = str(payload.get("siret") or "").strip()
        period = str(payload.get("period") or "").strip()
        if not siret or not period:
            continue
        company_id = resolve_company_id(siret)
        if not company_id:
            continue
        month_totals = payload.get("month_totals") or {}
        bucket = out.setdefault(str(company_id), {}).setdefault(
            period,
            {
                "gross_salary": 0.0,
                "net_imposable": 0.0,
                "pas": 0.0,
                "employee_charges": 0.0,
                "employer_charges": 0.0,
                "employee_count": 0,
                "employees_with_gross": 0,
                "employees_with_classified_employer_charges": 0,
                "employer_charges_source": "missing",
                "dsn_cotisations_detail": {
                    "employer_codes": {},
                    "reduction_codes": {},
                    "ignored_codes": {},
                    "unknown_codes": {},
                },
                "_low_brut_count": 0,
            },
        )
        bucket["employee_count"] += 1
        brut = float(month_totals.get("brut") or 0)
        if 0 < brut < RELIABLE_GROSS_MIN:
            bucket["_low_brut_count"] += 1
        pending.append((str(company_id), period, month_totals))

    for company_id, period, month_totals in pending:
        bucket = out[company_id][period]
        require_reliable = int(bucket.get("_low_brut_count") or 0) >= LOW_BRUT_PARTIAL_TRIGGER
        if not _month_totals_has_countable_gross(
            month_totals, require_reliable=require_reliable
        ):
            continue
        brut = float(month_totals.get("brut") or 0)
        bucket["employees_with_gross"] += 1
        bucket["gross_salary"] = round(bucket["gross_salary"] + brut, 2)
        bucket["net_imposable"] = round(
            bucket["net_imposable"] + float(month_totals.get("net_imposable") or 0), 2
        )
        bucket["pas"] = round(bucket["pas"] + float(month_totals.get("pas") or 0), 2)
        bucket["employee_charges"] = round(
            bucket["employee_charges"] + float(month_totals.get("employee_charges") or 0), 2
        )
        bucket["employer_charges"] = round(
            bucket["employer_charges"] + float(month_totals.get("employer_charges") or 0), 2
        )
        if str(month_totals.get("employer_charges_source") or "") == "dsn_classified":
            bucket["employees_with_classified_employer_charges"] += 1
        detail = month_totals.get("dsn_cotisations_detail")
        if isinstance(detail, dict):
            _merge_cotisation_detail(bucket["dsn_cotisations_detail"], detail)

    for periods in out.values():
        for bucket in periods.values():
            bucket.pop("_low_brut_count", None)
            gross = float(bucket.get("gross_salary") or 0)
            net = float(bucket.get("net_imposable") or 0)
            bucket["employee_charges"] = _normalize_employee_charges(
                float(bucket.get("employee_charges") or 0),
                brut=gross,
                net_imposable=net,
            )
            if float(bucket.get("employee_charges") or 0) <= 0 and gross > net:
                bucket["employee_charges"] = round(gross - net, 2)
            if gross > 0 and net > gross:
                sal = float(bucket.get("employee_charges") or 0)
                if sal <= 0:
                    sal = round(gross * 0.22, 2)
                    bucket["employee_charges"] = sal
                bucket["net_imposable"] = round(max(gross - sal, 0.0), 2)
                net = float(bucket["net_imposable"])
            emp_count = int(bucket.get("employee_count") or 0)
            with_gross = int(bucket.get("employees_with_gross") or 0)
            is_partial = emp_count > 0 and with_gross < emp_count
            has_classified_pat = (
                int(bucket.get("employees_with_classified_employer_charges") or 0) > 0
                or float(bucket.get("employer_charges") or 0) > 0
            )
            if (
                float(bucket.get("employer_charges") or 0) <= 0
                and gross > 0
                and not is_partial
                and not has_classified_pat
            ):
                bucket["employer_charges"] = _infer_employer_charges(
                    gross, float(bucket.get("employee_charges") or 0)
                )
                bucket["employer_charges_source"] = "estimated"
            elif has_classified_pat:
                bucket["employer_charges_source"] = "dsn_classified"

    return out


def rebuild_cumuls_with_previous_on_disk(
    employee_folder_name: str,
    month: int,
    month_totals: Dict[str, float],
    fallback_document: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Reconstruit le cumul YTD en chaînant sur le mois précédent déjà sur disque.
    Utilisé pour les imports mensuels isolés (sessions distinctes).
    """
    prev_month = month - 1 if month > 1 else 12
    prev_doc = read_cumuls_file(employee_folder_name, prev_month)
    if prev_doc:
        return build_cumuls_for_month(prev_doc, month_totals, month)
    return fallback_document
