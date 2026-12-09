"""Le « Net à payer avant impôt sur le revenu » imprimé : après acomptes, saisies et prêts.

Retour d'Elsa du 08/12 (LEWIS) : les acomptes, la saisie sur salaire et les prêts
étaient retirés du net payé, mais la ligne « Net à payer avant impôt » les
gardait (1 591,50 € pour un net payé de 1 141,50 €, impôt nul) : le bas du
bulletin ne s'additionnait plus. Quadra les retire avant cette ligne (1 205,20 €
sur son bulletin d'octobre). L'imprimé retire donc ces retenues sur le net du
montant calculé, comme le contrôle B06 (`anomalies_bulletin`) ; sans retenue,
rien ne change (185 bulletins sur 201 en octobre et novembre). La synthèse (net
social, DSN, attestations) ne bouge pas.

Un bulletin repris porte le net avant impôt de l'ancien logiciel : il le garde.
"""

from __future__ import annotations

from typing import Any, Mapping

#: Les retenues sur le net, retirées du net payé après le calcul du moteur.
RETENUES_SUR_LE_NET = (
    ("remboursements_avances", "total_rembourse"),
    ("retenues_saisies", "total_preleve"),
    ("remboursements_prets", "total_rembourse"),
)


def _retenu(bulletin: Mapping[str, Any], bloc: str, cle: str) -> float:
    valeur = bulletin.get(bloc)
    try:
        return float((valeur or {}).get(cle) or 0.0) if isinstance(valeur, Mapping) else 0.0
    except (TypeError, ValueError):
        return 0.0


def net_avant_impot_imprime(bulletin: Mapping[str, Any]) -> float | None:
    synthese = bulletin.get("synthese_net") if isinstance(bulletin.get("synthese_net"), Mapping) else {}
    du_calcul = synthese.get("net_social_avant_impot")
    if du_calcul is None or "reprise" in bulletin:
        return du_calcul
    retenues = sum(_retenu(bulletin, bloc, cle) for bloc, cle in RETENUES_SUR_LE_NET)
    try:
        return round(float(du_calcul) - retenues, 2) if retenues else du_calcul
    except (TypeError, ValueError):
        return du_calcul
