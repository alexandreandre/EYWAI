"""Régénérer le brouillon du mois juste après le geste sur une avance (S1b).

Retour d'Elsa du 03/12 (L1) : « ni modification, ni annulation, ni suppression
ne recalcule le bulletin ». Après la création d'une avance déjà versée, sa
modification, son annulation, l'enregistrement ou la suppression d'un
versement, les brouillons marqués « recalcul en attente » sont régénérés tout
de suite, par la même génération que l'écran de paie (les deux générateurs,
heures et forfait jours, choisis par le statut du salarié).

Jamais un bulletin validé : seul un bulletin encore en brouillon au moment de
le régénérer l'est, sans forcer un bulletin validé. La garde du calendrier n'est
forcée que si ce brouillon avait déjà été généré en la forçant (son
`payslip_data` porte `calendrier_incomplet_force` dans `avertissements_forces`) :
un brouillon généré sur un calendrier complet, dont un jour a été effacé depuis,
est refusé et garde sa marque, plutôt que de payer ce jour en entier sans le dire.
Si la génération échoue, le brouillon garde sa marque : il ne se valide pas
avant d'être régénéré, et la réponse dit lequel et pourquoi.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from app.core.logging import get_logger
from app.modules.saisies_avances.domain.rules import (
    STATUT_BULLETIN_BROUILLON,
    bulletin_importe,
    phrase_bulletins_recalcules,
    phrase_recalcul_echoue,
)

logger = get_logger("modules.saisies_avances.application.regeneration")

#: Clé interne du résultat d'un geste : les brouillons marqués, à régénérer.
CLE_BROUILLONS_MARQUES = "_brouillons_marques"

#: Code de l'avertissement que garde un bulletin généré en forçant le calendrier
#: (`payslips.application.commands._check_calendar_guard`, `_conserver_avertissements_forces`).
CODE_CALENDRIER_FORCE = "calendrier_incomplet_force"


def genere_en_forcant_le_calendrier(bulletin: dict[str, Any]) -> bool:
    """Vrai si ce bulletin a été généré en forçant un calendrier incomplet.

    Le forçage reste écrit sur le bulletin (`payslip_data.avertissements_forces`)
    tant qu'il vaut : une génération sur un calendrier redevenu complet l'efface.
    """
    donnees = bulletin.get("payslip_data")
    if not isinstance(donnees, dict):
        return False
    return any(
        isinstance(a, dict) and a.get("code") == CODE_CALENDRIER_FORCE
        for a in donnees.get("avertissements_forces") or []
    )


def _lire_le_bulletin(payslip_id: str) -> dict[str, Any] | None:
    from app.core.database import supabase

    r = (
        supabase.table("payslips")
        .select("id, employee_id, year, month, status, contract_period_id, origine, payslip_data")
        .eq("id", payslip_id)
        .maybe_single()
        .execute()
    )
    return r.data if r and r.data else None


def _generer(bulletin: dict[str, Any], demande_par: Any) -> tuple[bool, str]:
    """(réussi, raison) pour la génération du mois de ce bulletin."""
    from app.modules.payslips.application.commands import generate_payslip
    from app.modules.payslips.application.dto import GeneratePayslipInput

    resultat = generate_payslip(
        GeneratePayslipInput(
            employee_id=str(bulletin["employee_id"]),
            year=int(bulletin["year"]),
            month=int(bulletin["month"]),
            contract_period_id=bulletin.get("contract_period_id") or None,
            # Forcé seulement si ce brouillon l'avait déjà été (QA du 04/12,
            # société sans planning : sinon il restait marqué, sans recalcul).
            # Un brouillon généré sur un calendrier complet, dont un jour a été
            # effacé depuis, est refusé et garde sa marque (relecture du 04/12).
            # Jamais un bulletin validé : `regenerer_bulletin_valide` reste faux.
            force_calendrier_incomplet=genere_en_forcant_le_calendrier(bulletin),
            requested_by=str(demande_par) if demande_par else None,
            motif="Avance ou acompte changé : bulletin recalculé tout seul",
        )
    )
    if str(getattr(resultat, "status", "") or "") == "success":
        return True, ""
    return False, str(getattr(resultat, "message", "") or "génération en erreur")


def regenerer_les_brouillons(
    bulletins: Iterable[str], demande_par: Any = None
) -> tuple[list[tuple[int, int]], list[tuple[tuple[int, int], str]]]:
    """Régénère chaque brouillon donné (identifiants). Rend (mois recalculés,
    [(mois, raison)] des échecs). Un bulletin qui n'est plus un brouillon est
    laissé tel quel, sans rien dire : il n'était plus à régénérer."""
    recalcules: list[tuple[int, int]] = []
    echecs: list[tuple[tuple[int, int], str]] = []
    for payslip_id in dict.fromkeys(str(b) for b in bulletins if b):
        try:
            bulletin = _lire_le_bulletin(payslip_id)
        except Exception:  # il garde sa marque, l'écran le dit
            logger.warning("Bulletin %s illisible avant sa régénération", payslip_id, exc_info=True)
            continue
        if (
            not bulletin
            or bulletin.get("status") != STATUT_BULLETIN_BROUILLON
            or bulletin_importe(bulletin)
        ):
            continue
        mois = (int(bulletin["year"]), int(bulletin["month"]))
        try:
            reussi, raison = _generer(bulletin, demande_par)
        except Exception as exc:  # il garde sa marque, l'écran le dit
            logger.warning("Régénération du bulletin %s après une avance en échec", payslip_id, exc_info=True)
            reussi, raison = False, _raison_en_clair(exc)
        if reussi:
            recalcules.append(mois)
        else:
            echecs.append((mois, raison))
    return recalcules, echecs


def _raison_en_clair(exc: Exception) -> str:
    texte = str(getattr(exc, "message", "") or exc or "").strip()
    return texte or "erreur pendant le calcul"


def apres_le_geste(resultat: Any, demande_par: Any = None) -> Any:
    """Régénère les brouillons que le geste a marqués et réécrit ce que la
    réponse en dit : `bulletins_recalcules` (réussis), `a_regenerer` (échecs,
    qui gardent leur marque). Sans brouillon marqué, la réponse ne change pas."""
    if not isinstance(resultat, dict):
        return resultat
    marques = resultat.pop(CLE_BROUILLONS_MARQUES, None) or []
    if not marques:
        return resultat
    recalcules, echecs = regenerer_les_brouillons(marques, demande_par)
    resultat["bulletins_recalcules"] = phrase_bulletins_recalcules(recalcules)
    resultat["a_regenerer"] = phrase_recalcul_echoue(echecs)
    return resultat
