"""Complétude de la fiche paie d'un nouveau salarié.

Une embauche issue du module recrutement crée une fiche minimale (état civil et
contrat de base) sans les informations indispensables à la paie. Ce module
détermine les champs encore manquants pour finaliser l'intégration.
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

from app.shared.utils.iban import extract_iban, iban_bien_forme

# Champs essentiels pour finaliser la paie d'un salarié fraîchement embauché.
# Tuple (clé colonne employees, libellé affiché côté RH).
PAYROLL_REQUIRED_FIELDS: List[Tuple[str, str]] = [
    ("nir", "Numéro de sécurité sociale"),
    ("date_naissance", "Date de naissance"),
    ("adresse", "Adresse postale"),
    ("coordonnees_bancaires", "Coordonnées bancaires (RIB)"),
    ("salaire_de_base", "Rémunération"),
    # Sans type, la DSN déclarerait un CDI, et un apprenti perdrait ses
    # exonérations : pas de bulletin sans type de contrat (vidéo B, 02/11).
    ("contract_type", "Type de contrat"),
]


PAYROLL_ACTIVE_STATUSES = frozenset({"actif", "active"})
DEFAULT_EMPLOYMENT_STATUS = "actif"

#: Statuts dits en français dans les refus de paie (jamais le code brut).
_LIBELLES_STATUT = {
    "en_sortie": "en départ",
    "parti": "parti",
    "suspendu": "suspendu",
    "demissionnaire": "démissionnaire",
}


def _is_blank(value: Any) -> bool:
    """Considère None, chaîne vide, dict/list vides (ou entièrement vides) comme absent."""
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, dict):
        return len(value) == 0 or all(_is_blank(v) for v in value.values())
    if isinstance(value, (list, tuple, set)):
        return len(value) == 0
    return False


#: Modes de paiement du salaire sans virement : aucun RIB à exiger.
_MODES_SANS_VIREMENT = frozenset({"cheque", "especes"})


def paye_sans_virement(employee: Dict[str, Any]) -> bool:
    mode = str(employee.get("salary_payment_method") or "").strip().lower().replace("è", "e")
    return mode in _MODES_SANS_VIREMENT


def _is_payroll_field_missing(key: str, employee: Dict[str, Any]) -> bool:
    if key == "coordonnees_bancaires":
        # Un salarié payé par chèque ou en espèces n'a pas besoin de RIB.
        if paye_sans_virement(employee):
            return False
        # Un IBAN bien formé suffit à la paie : sa clé ou sa longueur fausse
        # bloquent le virement (aperçu), pas le calcul du bulletin.
        return not iban_bien_forme(extract_iban(employee.get(key)))
    return _is_blank(employee.get(key))


def missing_payroll_fields(employee: Dict[str, Any]) -> List[str]:
    """Libellés des champs paie manquants pour finaliser la fiche."""
    return [
        label
        for key, label in PAYROLL_REQUIRED_FIELDS
        if _is_payroll_field_missing(key, employee)
    ]


def is_profile_complete(employee: Dict[str, Any]) -> bool:
    return not missing_payroll_fields(employee)


#: Ce qui sert au virement, pas au calcul : un RIB absent n'arrête plus le
#: bulletin (01/12/2026). La DSN ne porte aucun RIB ; après le dépôt des DSN
#: par l'expert-comptable, la paie de novembre était refusée pour chaque
#: salarié. Comme pour l'IBAN faux (12/10) : la fiche dit « RIB à compléter »,
#: la liste de contrôle du mois le demande, le virement écarte le salarié.
_CHAMPS_DU_VIREMENT = frozenset({"coordonnees_bancaires"})


def missing_payslip_fields(employee: Dict[str, Any]) -> List[str]:
    """Libellés des champs manquants qui empêchent de calculer le bulletin."""
    return [
        label
        for key, label in PAYROLL_REQUIRED_FIELDS
        if key not in _CHAMPS_DU_VIREMENT and _is_payroll_field_missing(key, employee)
    ]


def fiche_suffit_au_bulletin(employee: Dict[str, Any]) -> bool:
    """Rien ne manque au calcul du bulletin (le RIB peut encore manquer)."""
    return not missing_payslip_fields(employee)


def enrich_employee_profile_completeness(employee: Dict[str, Any]) -> Dict[str, Any]:
    """Ajoute profile_complete et missing_payroll_fields au dict employé."""
    employee["profile_complete"] = is_profile_complete(employee)
    employee["missing_payroll_fields"] = missing_payroll_fields(employee)
    return employee


def is_payroll_eligible(employee: Dict[str, Any]) -> bool:
    """Salarié actif dont la fiche suffit au calcul — éligible à la génération de bulletins."""
    status = str(employee.get("employment_status") or DEFAULT_EMPLOYMENT_STATUS).lower()
    if status not in PAYROLL_ACTIVE_STATUSES:
        return False
    return not missing_payslip_fields(employee)


def payroll_block_reason(employee: Dict[str, Any]) -> str | None:
    """Message d'erreur si le salarié n'est pas éligible à la paie, sinon None."""
    status = str(employee.get("employment_status") or DEFAULT_EMPLOYMENT_STATUS).lower()
    missing = missing_payroll_fields(employee)
    if status == "en_onboarding":
        # Le refus tient au statut, pas à la fiche : même complète, elle ne suffit pas.
        motif = (
            "Ce collaborateur est encore en onboarding : la paie ne se génère que pour "
            "un collaborateur actif. Passez-le en « Actif » sur sa fiche."
        )
        if missing:
            motif += f" Il manque aussi : {', '.join(missing)}."
        return motif
    if status not in PAYROLL_ACTIVE_STATUSES:
        libelle = _LIBELLES_STATUT.get(status, "inconnu")
        return f"Ce collaborateur n'est pas actif (statut : {libelle})."
    missing = missing_payslip_fields(employee)
    if missing:
        return (
            "Impossible de générer un bulletin : fiche paie incomplète. "
            f"Manque : {', '.join(missing)}."
        )
    return None
