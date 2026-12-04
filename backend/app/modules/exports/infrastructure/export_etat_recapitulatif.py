"""État récapitulatif du mois en Excel ou en PDF : lit les bulletins du mois,
construit l'état (`etat_recapitulatif`) et l'écrit. Lecture seule : rien
n'est enregistré, pas même dans l'historique des exports."""

from __future__ import annotations

from typing import Any

from app.core.database import supabase
from app.modules.exports.infrastructure.etat_recapitulatif import (
    NOTES,
    etat_en_pdf,
    etat_en_xlsx,
    etat_recapitulatif,
)
from app.modules.exports.infrastructure.fiche_individuelle import est_brouillon
from app.shared.utils.export import format_period
from app.shared.utils.export_pdf import nom_de_la_societe, titre_du_pdf

FORMATS = ("xlsx", "pdf")


def _lire_mois(period: str) -> tuple[int, int]:
    try:
        annee, mois = (int(x) for x in str(period).split("-"))
    except ValueError:
        raise ValueError(f"Mois illisible : « {period} » (attendu AAAA-MM).") from None
    if not 1 <= mois <= 12:
        raise ValueError(f"Mois illisible : « {period} » (attendu AAAA-MM).")
    return annee, mois


def _bulletins_du_mois(company_id: str, annee: int, mois: int) -> list[dict[str, Any]]:
    reponse = (
        supabase.table("payslips")
        .select(
            "id, employee_id, status, origine, payslip_data, "
            "employees!inner(id, first_name, last_name, matricule, company_id)"
        )
        .eq("company_id", company_id)
        .eq("year", annee)
        .eq("month", mois)
        .execute()
    )
    return [b for b in (reponse.data or []) if isinstance(b.get("payslip_data"), dict)]


def generer_etat_recapitulatif(
    company_id: str,
    period: str,
    *,
    format: str = "xlsx",
    brouillons: bool = True,
) -> tuple[bytes, str]:
    """(contenu, nom du fichier). ValueError si le mois ou le format est
    illisible, ou si le mois n'a aucun bulletin."""
    if format not in FORMATS:
        raise ValueError("Format illisible : « xlsx » ou « pdf ».")
    annee, mois = _lire_mois(period)
    lus = _bulletins_du_mois(company_id, annee, mois)
    exclus = [b for b in lus if not brouillons and est_brouillon(b)]
    comptes = [b for b in lus if b not in exclus]
    libelle_du_mois = format_period(f"{annee}-{mois:02d}")
    if not comptes:
        if exclus:
            raise ValueError(
                f"Aucun bulletin validé pour {libelle_du_mois} : {len(exclus)} en brouillon. "
                "Validez-les ou comptez les brouillons."
            )
        raise ValueError(f"Aucun bulletin pour {libelle_du_mois} : générez d'abord les bulletins du mois.")

    colonnes, lignes = etat_recapitulatif(
        [(b.get("employees") or {}, b) for b in comptes]
    )
    titre = titre_du_pdf("État récapitulatif", nom_de_la_societe(company_id), libelle_du_mois)
    notes = [
        *NOTES,
        "Bulletins comptés : " + ("validés et brouillons." if brouillons else "validés seulement."),
    ]
    if exclus:
        n = len(exclus)
        notes.append(f"{n} bulletin{'s' if n > 1 else ''} en brouillon non compté{'s' if n > 1 else ''}.")
    if format == "pdf":
        contenu = etat_en_pdf(titre, colonnes, lignes, notes)
    else:
        contenu = etat_en_xlsx(titre, colonnes, lignes, notes)
    return contenu, f"etat-recapitulatif-{annee}-{mois:02d}.{format}"
