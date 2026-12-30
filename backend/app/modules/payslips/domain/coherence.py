"""Ce qui empêche de valider un bulletin, et ce qui dit qu'il est à régénérer.

Un bulletin dont le recalcul a échoué après une correction ne reflète plus ses
variables du mois ; un bulletin dont le mois précédent a changé depuis son
calcul porte des cumuls qui ne se suivent plus (audit du 28/09). Dans les deux
cas, le valider enverrait au salarié un bulletin faux.
"""

from __future__ import annotations

from typing import Any

from app.modules.payroll.domain.empreinte_entrees import (  # noqa: F401 — réexportés
    MESSAGE_A_RECALCULER,
    MESSAGE_A_REGENERER,
)
from app.modules.payroll.engine.corrections_manuelles import CLE_CORRECTIONS_EN_ATTENTE
from app.modules.payslips.domain.anomalies_bulletin import anomalies_critiques_actives
from app.modules.schedules.domain.conflits_arret import (
    CODE_ALERTE_MI_TEMPS_THERAPEUTIQUE,
)

_TOLERANCE = 0.011

CONSIGNE_ANOMALIE = "Corrigez le bulletin, ou acquittez cette alerte dans la revue du mois, avant de valider."

MESSAGE_RECALCUL_EN_ATTENTE = (
    "Le bulletin n'a pas été recalculé après la dernière correction : "
    "recalculez-le avant de le valider."
)

MESSAGE_CORRECTION_EN_ATTENTE = (
    "Une correction faite à la main ne trouve plus sa ligne : retirez-la ou "
    "reportez-la sur une autre ligne (onglet « Corriger ») avant de valider."
)


#: Un brouillon recalculé au bac à sable, le verdict pas encore là (lot 43) : la
#: validation attend quelques secondes, au lieu de valider un bulletin peut-être faux.
MESSAGE_VERIFICATION_EN_COURS = (
    "Martine vérifie encore ce bulletin : le planning a changé depuis son calcul, et "
    "elle le recalcule sans rien enregistrer pour savoir si un montant change. "
    "Réessayez dans quelques secondes."
)


#: Alertes critiques du moteur qui disent un bulletin faux, pas un point à
#: relire : la validation les refuse tant que le bulletin les porte. Elles ne
#: s'acquittent pas ; c'est le calcul qui les lève. Mi-temps thérapeutique :
#: l'alerte de TPT-a (heures écartées) n'est plus posée depuis TPT-b, qui paie
#: le temps travaillé ; un bulletin calculé avant reste refusé jusqu'à son recalcul.
CODES_QUI_INTERDISENT_LA_VALIDATION = frozenset({CODE_ALERTE_MI_TEMPS_THERAPEUTIQUE})


def alertes_du_moteur_qui_interdisent(payslip_data: dict[str, Any] | None) -> list[str]:
    """Les messages des alertes critiques du moteur qui interdisent la validation."""
    if not isinstance(payslip_data, dict):
        return []
    messages: list[str] = []
    for alerte in payslip_data.get("alertes_baremes") or []:
        if not isinstance(alerte, dict) or not alerte.get("critique"):
            continue
        if str(alerte.get("code") or "") not in CODES_QUI_INTERDISENT_LA_VALIDATION:
            continue
        message = str(alerte.get("message") or "").strip()
        if message and message not in messages:
            messages.append(message)
    return messages


def raisons_de_ne_pas_valider(
    payslip_data: dict[str, Any] | None,
    raison_a_recalculer: str | None = None,
    *,
    verification_en_cours: bool = False,
) -> list[str]:
    """Recalcul en attente, entrées changées depuis le calcul (`raison_a_recalculer`,
    la phrase qui dit quoi — None quand rien n'a changé ou qu'on ne sait pas),
    vérification au bac à sable en cours, ou alerte critique du moteur qui dit
    le bulletin faux (`CODES_QUI_INTERDISENT_LA_VALIDATION`)."""
    raisons: list[str] = []
    if isinstance(payslip_data, dict) and payslip_data.get("recalcul_en_attente"):
        marque = payslip_data["recalcul_en_attente"]
        # Posée par un changement d'avance (lot AV1) : elle dit lequel.
        motif = marque.get("motif") if isinstance(marque, dict) else None
        raisons.append(motif if isinstance(motif, str) and motif else MESSAGE_RECALCUL_EN_ATTENTE)
    if isinstance(payslip_data, dict) and payslip_data.get(CLE_CORRECTIONS_EN_ATTENTE):
        raisons.append(MESSAGE_CORRECTION_EN_ATTENTE)
    if raison_a_recalculer:
        raisons.append(raison_a_recalculer)
    if verification_en_cours:
        raisons.append(MESSAGE_VERIFICATION_EN_COURS)
    raisons.extend(alertes_du_moteur_qui_interdisent(payslip_data))
    raisons.extend(
        f"{alerte.message} {CONSIGNE_ANOMALIE}" for alerte in anomalies_critiques_actives(payslip_data)
    )
    return raisons


def _nombre(valeur: Any) -> float | None:
    if isinstance(valeur, bool):
        return None
    try:
        return float(valeur)
    except (TypeError, ValueError):
        return None


def cumul_brut(payslip_data: dict[str, Any] | None) -> float | None:
    """Le brut cumulé de l'année à la fin du mois, tel que le bulletin l'imprime."""
    bloc = (payslip_data or {}).get("cumuls") if isinstance(payslip_data, dict) else None
    if not isinstance(bloc, dict):
        return None
    interieur = bloc.get("cumuls") if isinstance(bloc.get("cumuls"), dict) else bloc
    return _nombre(interieur.get("brut_total"))


def a_regenerer(
    payslip_data: dict[str, Any] | None, cumul_brut_du_mois_precedent: float | None
) -> str | None:
    """La phrase à afficher quand les cumuls ne suivent plus le mois précédent.

    Le brut cumulé d'un mois moins son brut redonne le brut cumulé du mois
    d'avant ; si ce n'est plus le cas, le mois d'avant a été recalculé ou repris
    depuis. Rien à dire quand un des chiffres manque.
    """
    cumul = cumul_brut(payslip_data)
    brut = _nombre((payslip_data or {}).get("salaire_brut")) if isinstance(payslip_data, dict) else None
    if cumul is None or brut is None or cumul_brut_du_mois_precedent is None:
        return None
    if abs((cumul - brut) - cumul_brut_du_mois_precedent) > _TOLERANCE:
        return MESSAGE_A_REGENERER
    return None
