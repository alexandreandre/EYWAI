"""Le « Net à payer avant impôt sur le revenu » imprimé : le net payé plus l'impôt.

Retour d'Elsa du 08/12 (LEWIS) : les acomptes, la saisie sur salaire et les prêts
étaient retirés du net payé, mais la ligne « Net à payer avant impôt » les
gardait (1 591,50 € pour un net payé de 1 141,50 €, impôt nul) : le bulletin ne
s'additionnait plus. Quadra les retire avant cette ligne (1 205,20 € sur son
bulletin d'octobre). L'imprimé vaut donc le net payé plus l'impôt prélevé, ce qui
ne change rien sans retenue sur le net (185 bulletins sur 201 en octobre et
novembre). Le net social et la synthèse (DSN, attestations) ne bougent pas.

Un bulletin repris porte le net avant impôt de l'ancien logiciel : il le garde.
"""

from __future__ import annotations

from typing import Any, Mapping


def net_avant_impot_imprime(bulletin: Mapping[str, Any]) -> float | None:
    synthese = bulletin.get("synthese_net") if isinstance(bulletin.get("synthese_net"), Mapping) else {}
    du_calcul = synthese.get("net_social_avant_impot")
    impot = (synthese.get("impot_prelevement_a_la_source") or {}).get("montant")
    net_paye = bulletin.get("net_a_payer")
    if "reprise" in bulletin or net_paye is None or impot is None:
        return du_calcul
    try:
        return round(float(net_paye) + float(impot), 2)
    except (TypeError, ValueError):
        return du_calcul
