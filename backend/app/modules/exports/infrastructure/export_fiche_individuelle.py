"""Fiche individuelle d'un salarié en Excel ou en PDF (lot L18, 27/11/2026 ;
modes simple et détaillé, 04/12/2026).

Lit la fiche du salarié et ses bulletins enregistrés, construit la fiche
(`fiche_individuelle.construire_fiche`) et l'écrit dans un classeur : identité,
tableau des cumuls mois par mois, salaire de référence de l'indemnité de départ
et notes (mois non payés dans Martine). Le mode détaillé ajoute chaque rubrique
du brut et chaque cotisation, mois par mois, avec base, taux et montants, et
leurs totaux sur la période (`fiche_individuelle_detail`). Le PDF met le même
contenu en page (`export_pdf.xlsx_en_pdf`).
"""

from __future__ import annotations

import io
import re
import unicodedata
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.core.database import supabase
from app.modules.exports.infrastructure.fiche_individuelle import (
    MOIS_BROUILLON,
    MOIS_BROUILLON_EXCLU,
    MOIS_NON_PAYE,
    construire_fiche,
    libelle_court,
    libelle_long,
    lire_periode,
)
from app.modules.exports.infrastructure.fiche_individuelle_detail import (
    EN_TETES_BRUT,
    EN_TETES_COTISATIONS,
    EN_TETES_TOTAUX,
    detail_de_la_fiche,
)

MODES = ("simple", "detaille")
FORMATS = ("xlsx", "pdf")
TYPES_DE_CONTENU = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
}

_ENTETE = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
_SECTION = PatternFill(start_color="DCE6F1", end_color="DCE6F1", fill_type="solid")
_NON_PAYE = PatternFill(start_color="FFF2CC", end_color="FFF2CC", fill_type="solid")
_BROUILLON = PatternFill(start_color="FCE4D6", end_color="FCE4D6", fill_type="solid")
_EUROS = '#,##0.00'
_TOTAUX = {"SALAIRE BRUT", "NET IMPOSABLE", "NET A PAYER"}
_HEURES = {"Heures du salaire de base", "Heures supplémentaires"}


def _date_fr(valeur: Any) -> str:
    try:
        return date.fromisoformat(str(valeur)[:10]).strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return "non renseignée"


def _euros(valeur: Optional[float]) -> str:
    if valeur is None:
        return "—"
    return f"{valeur:,.2f} €".replace(",", " ").replace(".", ",")


def nom_complet(employe: Dict[str, Any]) -> str:
    prenom = str(employe.get("first_name") or "").strip()
    nom = str(employe.get("last_name") or "").strip().upper()
    return f"{prenom} {nom}".strip() or "Salarié"


def nom_du_fichier(
    employe: Dict[str, Any],
    debut: Tuple[int, int],
    fin: Tuple[int, int],
    *,
    mode: str = "simple",
    extension: str = "xlsx",
) -> str:
    ascii_ = unicodedata.normalize("NFKD", nom_complet(employe)).encode("ascii", "ignore").decode("ascii")
    base = re.sub(r"[^A-Za-z0-9]+", "-", ascii_).strip("-") or "salarie"
    suffixe = "-detaillee" if mode == "detaille" else ""
    return (
        f"fiche-individuelle{suffixe}-{base}-{debut[0]}-{debut[1]:02d}-{fin[0]}-{fin[1]:02d}.{extension}"
    )


#: Colonnes de taux : quatre décimales au plus (0,016 %), pas de format monétaire.
_COLONNES_TAUX = {"Taux", "Taux salarial %", "Taux patronal %"}
_COLONNES_QUANTITE = {"Quantité / base", "Mois"}


def _feuille_de_tableau(classeur: Workbook, titre: str, en_tetes: list[str], lignes: list[dict[str, Any]]) -> None:
    """Une feuille en tableau : en-tête figé et filtrable, nombres en nombres."""
    feuille = classeur.create_sheet(titre)
    for colonne, texte in enumerate(en_tetes, start=1):
        cellule = feuille.cell(row=1, column=colonne, value=texte)
        cellule.fill = _ENTETE
        cellule.font = Font(bold=True, color="FFFFFF")
    for numero, donnees in enumerate(lignes, start=2):
        for colonne, cle in enumerate(en_tetes, start=1):
            valeur = donnees.get(cle)
            cellule = feuille.cell(row=numero, column=colonne, value=valeur)
            if isinstance(valeur, float):
                if cle in _COLONNES_TAUX:
                    cellule.number_format = "0.####"
                elif cle not in _COLONNES_QUANTITE:
                    cellule.number_format = _EUROS
    feuille.freeze_panes = "A2"
    if lignes:
        feuille.auto_filter.ref = f"A1:{get_column_letter(len(en_tetes))}{len(lignes) + 1}"
    for colonne, cle in enumerate(en_tetes, start=1):
        largeur = 46 if cle in ("Libellé",) else 30 if cle in ("Rubrique", "Bulletin", "Partie") else 15
        feuille.column_dimensions[get_column_letter(colonne)].width = largeur


def _ajouter_le_detail(classeur: Workbook, detail: dict[str, list[dict[str, Any]]]) -> None:
    _feuille_de_tableau(classeur, "Brut mois par mois", EN_TETES_BRUT, detail["brut"])
    _feuille_de_tableau(classeur, "Cotisations mois par mois", EN_TETES_COTISATIONS, detail["cotisations"])
    _feuille_de_tableau(classeur, "Totaux de la période", EN_TETES_TOTAUX, detail["totaux"])


def fiche_en_xlsx(fiche: Dict[str, Any], detail: dict[str, list[dict[str, Any]]] | None = None) -> bytes:
    employe = fiche["employe"]
    mois = fiche["mois"]
    classeur = Workbook()
    feuille = classeur.active
    feuille.title = "Fiche individuelle"
    gras = Font(bold=True)

    feuille.cell(row=1, column=1, value=f"Fiche individuelle — {nom_complet(employe)}").font = Font(bold=True, size=14)
    identite = [
        ("Matricule", employe.get("matricule") or "non renseigné"),
        ("Date d'entrée", _date_fr(employe.get("hire_date"))),
        ("Emploi", employe.get("job_title") or "non renseigné"),
        ("Statut", employe.get("statut") or "non renseigné"),
        ("Contrat", employe.get("contract_type") or "non renseigné"),
        ("Période", f"de {libelle_long(fiche['debut'])} à {libelle_long(fiche['fin'])}"),
        ("Bulletins comptés", fiche.get("bulletins_comptes") or "validés et brouillons"),
    ]
    ligne = 2
    for libelle, valeur in identite:
        feuille.cell(row=ligne, column=1, value=libelle).font = gras
        feuille.cell(row=ligne, column=2, value=str(valeur))
        ligne += 1

    ligne += 1
    entetes = ["Rubrique", *(libelle_court(m) for m in mois), "Total"]
    for colonne, texte in enumerate(entetes, start=1):
        cellule = feuille.cell(row=ligne, column=colonne, value=texte)
        cellule.fill = _ENTETE
        cellule.font = Font(bold=True, color="FFFFFF")
        cellule.alignment = Alignment(horizontal="center")
    feuille.freeze_panes = feuille.cell(row=ligne + 1, column=2)
    ligne += 1

    section_precedente = None
    for donnees in fiche["lignes"]:
        if donnees["section"] != section_precedente and donnees["section"] in ("brut", "synthese"):
            titre = "Éléments du brut" if donnees["section"] == "brut" else "Synthèse du mois"
            cellule = feuille.cell(row=ligne, column=1, value=titre)
            cellule.font = gras
            for colonne in range(1, len(entetes) + 1):
                feuille.cell(row=ligne, column=colonne).fill = _SECTION
            ligne += 1
        section_precedente = donnees["section"]
        feuille.cell(row=ligne, column=1, value=donnees["libelle"]).font = (
            gras if donnees["libelle"] in _TOTAUX else Font()
        )
        for colonne, m in enumerate(mois, start=2):
            valeur = donnees["valeurs"].get(m)
            cellule = feuille.cell(row=ligne, column=colonne, value=valeur)
            if isinstance(valeur, float) and donnees["libelle"] not in _HEURES:
                cellule.number_format = _EUROS
            etat = str(fiche["lignes"][0]["valeurs"].get(m) or "")
            if etat == MOIS_NON_PAYE:
                cellule.fill = _NON_PAYE
            elif etat.startswith((MOIS_BROUILLON, MOIS_BROUILLON_EXCLU)):
                cellule.fill = _BROUILLON
        total = feuille.cell(row=ligne, column=len(entetes), value=donnees["total"])
        total.font = gras
        if isinstance(donnees["total"], float) and donnees["libelle"] not in _HEURES:
            total.number_format = _EUROS
        ligne += 1

    reference = fiche["reference"]
    ligne += 1
    feuille.cell(
        row=ligne,
        column=1,
        value=(
            f"Salaire de référence de l'indemnité de départ, calculé sur les {fiche['mois_reference']}"
            if fiche.get("mois_reference")
            else "Salaire de référence de l'indemnité de départ : aucun bulletin dans Martine "
            f"jusqu'à {libelle_long(fiche['fin'])}"
        ),
    ).font = Font(bold=True, size=12)
    ligne += 1
    if reference.formule == "contrat":
        lignes_reference: List[Tuple[str, Any]] = [
            ("Salaire de référence retenu", reference.retenu),
            ("Calcul", reference.phrase()),
        ]
    else:
        lignes_reference = [
            (f"Moyenne des 12 derniers mois ({reference.mois_lus} bulletins lus)", reference.moyenne_douze_mois),
            ("Tiers des 3 derniers mois (primes annuelles à due proportion)", reference.tiers_trois_mois),
            ("Salaire de référence retenu (le plus favorable, C. trav. R1234-4)", reference.retenu),
        ]
    if reference.arret:
        lignes_reference.append(("Arrêt maladie", reference.arret))
    lignes_reference += [("À vérifier", alerte) for alerte in reference.alertes]
    lignes_reference += [("Note", note) for note in fiche.get("notes_reference", [])]
    for libelle, valeur in lignes_reference:
        feuille.cell(row=ligne, column=1, value=libelle).font = gras
        cellule = feuille.cell(row=ligne, column=2, value=valeur)
        if isinstance(valeur, float):
            cellule.number_format = _EUROS
        ligne += 1

    ligne += 1
    feuille.cell(row=ligne, column=1, value="Notes").font = gras
    ligne += 1
    for note in fiche["notes"]:
        feuille.cell(row=ligne, column=1, value=note)
        ligne += 1

    feuille.column_dimensions["A"].width = 58
    for colonne in range(2, len(entetes) + 1):
        feuille.column_dimensions[get_column_letter(colonne)].width = 14

    if detail is not None:
        _ajouter_le_detail(classeur, detail)

    sortie = io.BytesIO()
    classeur.save(sortie)
    return sortie.getvalue()


def fiche_en_pdf(fiche: dict[str, Any], detail: dict[str, list[dict[str, Any]]] | None = None) -> bytes:
    """Le même contenu que l'Excel, mis en page : le tableau des mois d'abord,
    l'identité, le salaire de référence et les notes ensuite, puis le détail."""
    from app.shared.utils.export_pdf import xlsx_en_pdf

    employe = fiche["employe"]
    mois = fiche["mois"]
    classeur = Workbook()
    tableau = classeur.active
    tableau.title = "Mois par mois"
    tableau.append(["Rubrique", *(libelle_court(m) for m in mois), "Total"])
    section_precedente = None
    for donnees in fiche["lignes"]:
        if donnees["section"] != section_precedente and donnees["section"] in ("brut", "synthese"):
            tableau.append(["Éléments du brut" if donnees["section"] == "brut" else "Synthèse du mois"])
        section_precedente = donnees["section"]
        tableau.append([donnees["libelle"], *(donnees["valeurs"].get(m) for m in mois), donnees["total"]])

    infos = classeur.create_sheet("Identité, référence et notes")
    infos.append(["Rubrique", "Valeur"])
    for libelle, valeur in (
        ("Salarié", nom_complet(employe)),
        ("Matricule", employe.get("matricule") or "non renseigné"),
        ("Date d'entrée", _date_fr(employe.get("hire_date"))),
        ("Emploi", employe.get("job_title") or "non renseigné"),
        ("Période", f"de {libelle_long(fiche['debut'])} à {libelle_long(fiche['fin'])}"),
        ("Bulletins comptés", fiche.get("bulletins_comptes") or "validés et brouillons"),
    ):
        infos.append([libelle, str(valeur)])
    reference = fiche["reference"]
    if reference.formule == "contrat":
        infos.append(["Salaire de référence retenu", reference.retenu])
        infos.append(["Calcul", reference.phrase()])
    else:
        infos.append(["Moyenne des 12 derniers mois", reference.moyenne_douze_mois])
        infos.append(["Tiers des 3 derniers mois", reference.tiers_trois_mois])
        infos.append(["Salaire de référence retenu (R1234-4)", reference.retenu])
    if fiche.get("mois_reference"):
        infos.append(["Mois du salaire de référence", fiche["mois_reference"]])
    for alerte in reference.alertes:
        infos.append(["À vérifier", alerte])
    for note in [*fiche.get("notes_reference", []), *fiche["notes"]]:
        infos.append(["Note", note])

    if detail is not None:
        for titre, en_tetes, lignes in (
            ("Brut mois par mois", EN_TETES_BRUT, detail["brut"]),
            ("Cotisations mois par mois", EN_TETES_COTISATIONS, detail["cotisations"]),
            ("Totaux de la période", EN_TETES_TOTAUX, detail["totaux"]),
        ):
            feuille = classeur.create_sheet(titre)
            feuille.append(en_tetes)
            for donnees in lignes:
                feuille.append([donnees.get(cle) for cle in en_tetes])

    sortie = io.BytesIO()
    classeur.save(sortie)
    titre = "Fiche individuelle détaillée" if detail is not None else "Fiche individuelle"
    return xlsx_en_pdf(
        sortie.getvalue(),
        f"{titre} — {nom_complet(employe)} — de {libelle_long(fiche['debut'])} à {libelle_long(fiche['fin'])}",
    )


_COLONNES_EMPLOYE = (
    "id, company_id, first_name, last_name, matricule, hire_date, job_title, statut, "
    "contract_type, salaire_de_base, duree_hebdomadaire, specificites_paie"
)


def generer_fiche_individuelle(
    company_id: str,
    employee_id: str,
    debut: Optional[str] = None,
    fin: Optional[str] = None,
    *,
    mode: str = "simple",
    format: str = "xlsx",
    brouillons: bool = True,
    aujourd_hui: Optional[date] = None,
) -> Tuple[bytes, str]:
    """(contenu du fichier, nom du fichier). ValueError si le salarié n'est
    pas de la société, si la période, le mode ou le format est illisible.

    `mode` : « simple » (cumuls mois par mois) ou « detaille » (en plus, chaque
    rubrique et chaque cotisation avec base, taux et montants). `brouillons`
    faux : seuls les bulletins validés sont comptés."""
    if mode not in MODES:
        raise ValueError("Mode illisible : « simple » ou « detaille ».")
    if format not in FORMATS:
        raise ValueError("Format illisible : « xlsx » ou « pdf ».")
    aujourd_hui = aujourd_hui or date.today()
    premier, dernier = lire_periode(debut, fin, aujourd_hui)
    employes = (
        supabase.table("employees")
        .select(_COLONNES_EMPLOYE)
        .eq("id", employee_id)
        .eq("company_id", company_id)
        .limit(1)
        .execute()
        .data
    ) or []
    if not employes:
        raise ValueError("Salarié non trouvé dans cette société.")
    employe = employes[0]
    # Deux ans avant la fin : le salaire de référence remonte avant un arrêt.
    annee_min = min(premier[0], dernier[0] - 2)
    bulletins = (
        supabase.table("payslips")
        .select("year, month, status, origine, payslip_data")
        .eq("company_id", company_id)
        .eq("employee_id", employee_id)
        .gte("year", annee_min)
        .lte("year", dernier[0])
        .execute()
        .data
    ) or []
    fiche = construire_fiche(employe, bulletins, premier, dernier, aujourd_hui=aujourd_hui, brouillons=brouillons)
    detail = detail_de_la_fiche(fiche) if mode == "detaille" else None
    contenu = fiche_en_pdf(fiche, detail) if format == "pdf" else fiche_en_xlsx(fiche, detail)
    return contenu, nom_du_fichier(employe, premier, dernier, mode=mode, extension=format)
