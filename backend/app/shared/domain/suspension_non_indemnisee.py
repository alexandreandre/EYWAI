"""Suspensions du contrat sans indemnisation : leurs bornes, posées sur les jours du planning.

CCN de la métallurgie, annexe 9, art. 9.2.b (frais de santé, Légifrance KALIARTI000046315266) et
art. 15.2.b (prévoyance, KALIARTI000046315320), ouverts le 28/11/2026 : « salariés dont le contrat
de travail est suspendu et ne donne lieu à aucune indemnisation », « notamment » :
- congé sabbatique (L. 3142-28 et s.) ;
- congé parental d'éducation total (L. 1225-47 et s.) ;
- congé pour création d'entreprise (L. 3142-105 et s.) ;
- congé sans solde, tel que convenu après accord entre l'employeur et le salarié.

Dans Martine, tous se saisissent en congé sans solde (`absence_requests.type = sans_solde`) : le
congé parental porte en plus son sous-type ; l'import DSN range le sabbatique (639) et la création
d'entreprise (635) en sans solde. Un arrêt de travail n'en est pas : indemnisé par la Sécurité
sociale, il garde les garanties (art. 9.2.a). Une absence injustifiée non plus (pas une suspension
convenue).

Les périodes servent au mois de la mutuelle : le texte compte en mois civils à partir du mois « au
cours duquel intervient cette suspension ». Les demandes qui se suivent (lendemain, ou après un
week-end) forment une seule suspension.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any

#: Clé de la saisie du mois (saisies/MM.json) : les suspensions du salarié, chaînées, que
#: les deux générateurs passent au moteur ({"debut", "fin"} ISO).
CLE_SUSPENSIONS_DU_SALARIE = "suspensions_non_indemnisees"

#: Type de demande d'une suspension non indemnisée (congé parental compris).
TYPE_DEMANDE_SUSPENSION = "sans_solde"


def est_suspension_non_indemnisee(demande: Mapping[str, Any] | None) -> bool:
    if not demande:
        return False
    return (
        str(demande.get("type") or "") == TYPE_DEMANDE_SUSPENSION
        and str(demande.get("status") or "validated") == "validated"
    )


def _se_suivent(fin: date, debut: date) -> bool:
    """Aucun jour ouvré entre la fin d'une demande et le début de la suivante."""
    jour = fin + timedelta(days=1)
    while jour < debut:
        if jour.weekday() < 5:
            return False
        jour += timedelta(days=1)
    return True


def periodes_de_suspension(demandes: Any) -> list[dict[str, str]]:
    """Les suspensions non indemnisées validées, chaînées ; des {"debut", "fin"} ISO triés."""
    bornes: list[tuple[date, date]] = []
    for demande in demandes or ():
        if not est_suspension_non_indemnisee(demande):
            continue
        jours = sorted(str(j)[:10] for j in demande.get("selected_days") or [] if j)
        if jours:
            bornes.append((date.fromisoformat(jours[0]), date.fromisoformat(jours[-1])))
    chaines: list[list[date]] = []
    for debut, fin in sorted(bornes):
        if chaines and (debut <= chaines[-1][1] + timedelta(days=1) or _se_suivent(chaines[-1][1], debut)):
            chaines[-1][1] = max(chaines[-1][1], fin)
        else:
            chaines.append([debut, fin])
    return [{"debut": d.isoformat(), "fin": f.isoformat()} for d, f in chaines]


def bornes(periode: Mapping[str, Any] | None) -> tuple[date, date] | None:
    """Les bornes d'une période {"debut", "fin"} ISO, ou None."""
    if not isinstance(periode, Mapping):
        return None
    try:
        debut = date.fromisoformat(str(periode.get("debut"))[:10])
        fin = date.fromisoformat(str(periode.get("fin"))[:10])
    except ValueError:
        return None
    return (debut, fin) if debut <= fin else None


__all__ = [
    "CLE_SUSPENSIONS_DU_SALARIE",
    "TYPE_DEMANDE_SUSPENSION",
    "bornes",
    "est_suspension_non_indemnisee",
    "periodes_de_suspension",
]
