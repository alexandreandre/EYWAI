"""Tableau des charges au format de l'expert-comptable (modèle Silae de Murillon,
novembre 2026, reçu le 23/12) : par organisme, une ligne par cotisation et par
taux avec code, libellé, nombre de salariés, base, taux total, montant total et
code DUCS ; un total par organisme et le total des charges.

Les données sont celles du tableau au format de Quadra (`tableau_des_charges`) :
seule la présentation change. Le code DUCS des cotisations Urssaf est le code type
de personnel (CTP) suivi de D (déplafonné) ou P (plafonné), comme sur le
bordereau ; les autres organismes n'en ont pas ici (leurs références de contrat
sont dans les réglages DSN).
"""

from __future__ import annotations

from app.modules.exports.domain.accounting_plan import ORGANISME_URSSAF
from app.modules.exports.domain.tableau_des_charges import LigneDeCharge

#: Réductions : leur CTP ne dépend pas d'une assiette (bordereau sans D ni P).
_CTP_DES_REDUCTIONS = {
    "reduction_generale": "668",
    "reduction_hs_salariale": "003",
    "deduction_hs_patronale": "004",
}


def code_ducs(ligne: LigneDeCharge, organisme: str) -> str:
    """CTP et qualifiant d'une ligne Urssaf (« 100D », « 100P », « 668 ») ; sinon vide."""
    if organisme != ORGANISME_URSSAF:
        return ""
    if ligne.coti_id in _CTP_DES_REDUCTIONS:
        return _CTP_DES_REDUCTIONS[ligne.coti_id]
    from app.modules.dsn_export.domain.agregats import ctp_du_code
    from app.modules.dsn_export.domain.cotisation_mapping import (
        REGLES,
        resolve_dsn_cotisation_code,
    )

    regle = REGLES.get(ligne.coti_id)
    try:
        code = regle.code if regle else resolve_dsn_cotisation_code(ligne.coti_id, ligne.libelle)
    except Exception:  # noqa: BLE001 — une ligne inconnue reste sans code
        return ""
    if not code:
        return ""
    if regle:
        base = regle.base
    else:
        # Rubrique sans règle de base (maladie, allocations, CSG…) : le libellé dit
        # seulement si elle est plafonnée.
        libelle = ligne.libelle.lower()
        plafonnee = "plafonn" in libelle and "déplafonn" not in libelle and "deplafonn" not in libelle
        base = "02" if plafonnee else "03"
    taux: float | None = ligne.taux_total
    try:
        trouve = ctp_du_code(code, base, float(taux or 0.0))
    except Exception:  # noqa: BLE001
        return ""
    if not trouve:
        return ""
    ctp, qualifiant = trouve
    return f"{ctp}{'P' if qualifiant == '921' else 'D' if qualifiant == '920' else ''}"
