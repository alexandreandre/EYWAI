"""« Tableau des charges » d'un mois : la feuille Excel et le PDF.

Deux modèles pour les mêmes données (`domain/tableau_des_charges`) : le détail par organisme,
celui de la gestionnaire de paie (`domain/tableau_par_organisme`), et celui de
l'expert-comptable (`domain/tableau_expert_comptable`).
"""

from __future__ import annotations

import calendar
import io
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.worksheet import Worksheet

from app.modules.exports.domain.tableau_des_charges import (
    ORGANISME_DGFIP,
    Effectif,
    LigneDeCharge,
    TableauDesCharges,
    compter_effectif,
    construire_tableau,
)
from app.modules.exports.domain.tableau_par_organisme import Bloc, blocs_par_organisme

COLONNES = ("", "BASE", "Taux", "Montant", "Taux", "Montant", "Taux", "Montant")
GROUPES = (("CHARGES TOTALES", 3, 4), ("CHARGES SALARIALES", 5, 6), ("CHARGES PATRONALES", 7, 8))
FORMAT_MONTANT = "#,##0.00;-#,##0.00;"
FORMAT_TAUX = "0.0000;-0.0000;"
GRIS = PatternFill(start_color="EDEDED", end_color="EDEDED", fill_type="solid")
TRAIT = Side(style="thin", color="999999")


def _maintenant() -> datetime:
    return datetime.now(ZoneInfo("Europe/Paris"))


def _sexe(salarie: Dict[str, Any]) -> Optional[str]:
    """Le premier chiffre du numéro de sécurité sociale fait foi, comme dans la DSN."""
    return {"1": "M", "2": "F"}.get(str(salarie.get("nir") or "")[:1]) or salarie.get("sexe")


def _presents_dans_le_mois(company_id: str, period: str) -> Effectif:
    """Les salariés sous contrat au moins un jour du mois, payés ou non."""
    from app.core.database import supabase

    annee, mois = map(int, period.split("-"))
    debut, fin = date(annee, mois, 1), date(annee, mois, calendar.monthrange(annee, mois)[1])
    salaries = (
        supabase.table("employees").select("id, sexe, nir, hire_date").eq("company_id", company_id)
        .lte("hire_date", fin.isoformat()).execute().data or []
    )
    departs: Dict[Any, List[date]] = {}
    ids = [s["id"] for s in salaries]
    if ids:
        for sortie in (
            supabase.table("employee_exits").select("employee_id, last_working_day, status")
            .in_("employee_id", ids).execute().data or []
        ):
            if sortie.get("last_working_day") and sortie.get("status") != "annulee":
                departs.setdefault(sortie["employee_id"], []).append(
                    date.fromisoformat(str(sortie["last_working_day"])[:10])
                )
    return compter_effectif(
        _sexe(s) for s in salaries
        if not any(
            date.fromisoformat(str(s["hire_date"])[:10]) <= depart < debut for depart in departs.get(s["id"], [])
        )
    )


def donnees_du_tableau(company_id: str, period: str, employee_ids: Optional[List[str]] = None) -> TableauDesCharges:
    """Les bulletins du mois, l'impôt à la source par taux et le sexe des salariés."""
    from app.core.database import supabase
    from app.modules.exports.infrastructure.export_ecritures_comptables import get_payslip_data_for_od

    bulletins, _ = get_payslip_data_for_od(company_id, period, employee_ids, "charges_sociales")
    ids = [b["payslip_id"] for b in bulletins if b.get("payslip_id")]
    pas: Dict[Any, Any] = {}
    if ids:
        for r in supabase.table("payslips").select("id, payslip_data").in_("id", ids).execute().data or []:
            synthese = (r.get("payslip_data") or {}).get("synthese_net") or {}
            pas[r["id"]] = synthese.get("impot_prelevement_a_la_source")
    salaries = [b["employee_id"] for b in bulletins if b.get("employee_id")]
    sexes: Dict[Any, Any] = {}
    if salaries:
        for r in supabase.table("employees").select("id, sexe, nir").in_("id", salaries).execute().data or []:
            sexes[r["id"]] = _sexe(r)
    tableau = construire_tableau(
        {**b, "pas": pas.get(b.get("payslip_id")), "sexe": sexes.get(b.get("employee_id"))} for b in bulletins
    )
    if not employee_ids:
        tableau.presents = _presents_dans_le_mois(company_id, period)
    return tableau


def _phrase_effectif(titre: str, effectif: Effectif) -> str:
    inconnus = f" Non renseigné : {effectif.non_renseignes}" if effectif.non_renseignes else ""
    return f"{titre} : {effectif.total} (Femmes : {effectif.femmes} Hommes : {effectif.hommes}{inconnus})"


def _pied(tableau: TableauDesCharges) -> List[str]:
    payes = Effectif(tableau.payes, tableau.femmes, tableau.hommes)
    lignes = [_phrase_effectif("Employés payés sur la période", payes)]
    if tableau.presents is not None:
        lignes.append(_phrase_effectif("Effectif présent sur la période", tableau.presents))
    return lignes


#: Libellé, base, puis taux et montant : total, salarial, patronal.
Rangee = Tuple[str, List[Optional[float]], bool]


def _rangees(tableau: TableauDesCharges, period: str) -> List[Rangee]:
    """Les lignes du tableau, communes à l'Excel et au PDF ; vrai = ligne de total."""
    rangees: List[Rangee] = []

    def total(titre: str, montants: Any) -> None:
        rangees.append((f">>>> {titre}", [None, None, montants.total, None, montants.salarial or None,
                                          None, montants.patronal or None], True))

    for bloc in blocs_par_organisme(tableau, period):
        for l in bloc.lignes:
            libelle = f"{l.code} {l.libelle}" if l.code else l.libelle
            rangees.append((libelle, [l.base or None, l.taux_total or None, l.montant_total, l.taux_salarial or None,
                                      l.montant_salarial or None, l.taux_patronal or None,
                                      l.montant_patronal or None], False))
        total(bloc.titre, bloc)
    total("TOTAUX GÉNÉRAUX", tableau)
    if tableau.ecart_salarial or tableau.ecart_patronal:
        ecart = Bloc(titre="", salarial=tableau.ecart_salarial, patronal=tableau.ecart_patronal)
        total("Écart avec le total imprimé sur les bulletins", ecart)
    return rangees


def _titre(period: str) -> str:
    annee, mois = period.split("-")
    return f"TABLEAU DES CHARGES DE {mois}/{annee[2:]} - En Euros"


def _adresse(societe: Dict[str, Any]) -> Tuple[str, str]:
    ville = " ".join(str(v) for v in (societe.get("adresse_code_postal"), societe.get("adresse_ville")) if v)
    return str(societe.get("adresse_rue") or ""), ville


def ecrire_tableau_des_charges(
    ws: Worksheet,
    tableau: TableauDesCharges,
    period: str,
    societe: Optional[Dict[str, Any]] = None,
    maintenant: Optional[datetime] = None,
) -> None:
    """La feuille « détail par organisme », au modèle de la gestionnaire de paie."""
    societe = societe or {}
    maintenant = maintenant or _maintenant()
    gras = Font(bold=True)
    nb = len(COLONNES)

    ws.cell(row=1, column=1, value=societe.get("company_name") or "").font = gras
    for row, texte in enumerate(_adresse(societe), start=1):
        ws.cell(row=row, column=nb, value=texte).alignment = Alignment(horizontal="right")
    ws.cell(row=2, column=1, value=f"Le : {maintenant:%d/%m/%Y à %H:%M}")
    ws.cell(row=3, column=1, value="Dossier tenu en euros")
    for row, texte, police in ((5, _titre(period), Font(bold=True, size=13)), (6, "Totaux Généraux", gras)):
        ws.cell(row=row, column=1, value=texte).font = police
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=nb)
        ws.cell(row=row, column=1).alignment = Alignment(horizontal="center")

    for titre, debut, fin in GROUPES:
        ws.cell(row=8, column=debut, value=titre).font = gras
        ws.merge_cells(start_row=8, start_column=debut, end_row=8, end_column=fin)
        ws.cell(row=8, column=debut).alignment = Alignment(horizontal="center")
    for col, titre in enumerate(COLONNES, start=1):
        c = ws.cell(row=9, column=col, value=titre or None)
        c.font = gras
        c.alignment = Alignment(horizontal="center")
        c.border = Border(bottom=TRAIT)

    ligne = 10
    for libelle, valeurs, est_total in _rangees(tableau, period):
        ws.cell(row=ligne, column=1, value=libelle)
        for col, valeur in enumerate(valeurs, start=2):
            c = ws.cell(row=ligne, column=col, value=valeur)
            c.number_format = FORMAT_TAUX if col in (3, 5, 7) else FORMAT_MONTANT
        if est_total:
            for col in range(1, nb + 1):
                ws.cell(row=ligne, column=col).fill = GRIS
                ws.cell(row=ligne, column=col).font = gras
        ligne += 1
    for i, texte in enumerate(_pied(tableau)):
        ws.cell(row=ligne + 1 + i, column=1, value=texte)

    for col, largeur in zip("ABCDEFGH", (58, 13, 10, 13, 10, 13, 10, 13)):
        ws.column_dimensions[col].width = largeur
    ws.freeze_panes = "A10"
    ws.print_title_rows = "8:9"
    ws.page_setup.orientation = "portrait"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0


def _nombre_imprime(valeur: Optional[float], decimales: int) -> str:
    if valeur is None:
        return ""
    return f"{valeur:,.{decimales}f}".replace(",", "\u00a0").replace(".", ",")


def tableau_des_charges_en_pdf(
    tableau: TableauDesCharges,
    period: str,
    societe: Optional[Dict[str, Any]] = None,
    maintenant: Optional[datetime] = None,
) -> bytes:
    """Le même tableau en PDF, A4 debout : en-tête de la société, colonnes et titres de
    colonnes repris à chaque page, totaux grisés, taux à quatre décimales."""
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

    societe = societe or {}
    maintenant = maintenant or _maintenant()
    largeur, hauteur = A4
    marge = 8 * mm
    bandeau = 26 * mm

    def entete(page, doc) -> None:
        page.saveState()
        haut = hauteur - marge
        page.setLineWidth(0.8)
        page.rect(marge, haut - bandeau, largeur - 2 * marge, bandeau)
        page.setFont("Helvetica-Bold", 9)
        page.drawString(marge + 3 * mm, haut - 5 * mm, str(societe.get("company_name") or ""))
        page.setFont("Helvetica", 8)
        for i, texte in enumerate((f"Le : {maintenant:%d/%m/%Y à %H:%M}", "Dossier tenu en euros", f"Page : {doc.page}")):
            page.drawString(marge + 3 * mm, haut - (9 + 4 * i) * mm, texte)
        for i, texte in enumerate(_adresse(societe)):
            page.drawRightString(largeur - marge - 3 * mm, haut - (5 + 4 * i) * mm, texte)
        page.setFont("Helvetica-Bold", 12)
        page.drawCentredString(largeur / 2, haut - 19.5 * mm, _titre(period))
        page.setFont("Helvetica-Bold", 9)
        page.drawCentredString(largeur / 2, haut - 23.5 * mm, "Totaux Généraux")
        page.restoreState()

    normal = ParagraphStyle("ligne", fontName="Helvetica", fontSize=7, leading=8.4)
    gras = ParagraphStyle("total", parent=normal, fontName="Helvetica-Bold")
    donnees: List[List[Any]] = [
        ["", "BASE", "CHARGES TOTALES", "", "CHARGES SALARIALES", "", "CHARGES PATRONALES", ""],
        ["", "", "Taux", "Montant", "Taux", "Montant", "Taux", "Montant"],
    ]
    style: List[Tuple[Any, ...]] = [
        ("FONT", (0, 0), (-1, -1), "Helvetica", 7),
        ("FONT", (0, 0), (-1, 1), "Helvetica-Bold", 7),
        ("ALIGN", (1, 0), (-1, 1), "CENTER"),
        ("ALIGN", (1, 2), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 1.6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1.6),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("BOX", (0, 0), (-1, -1), 0.8, colors.black),
        ("LINEAFTER", (0, 0), (-1, -1), 0.4, colors.black),
        ("LINEBELOW", (0, 1), (-1, 1), 0.8, colors.black),
        ("LINEBELOW", (0, "splitlast"), (-1, "splitlast"), 0.8, colors.black),
        ("SPAN", (2, 0), (3, 0)), ("SPAN", (4, 0), (5, 0)), ("SPAN", (6, 0), (7, 0)),
    ]
    for libelle, valeurs, est_total in _rangees(tableau, period):
        rang = len(donnees)
        donnees.append([Paragraph(escape(libelle), gras if est_total else normal)] + [
            _nombre_imprime(v, 4 if col in (1, 3, 5) else 2) for col, v in enumerate(valeurs)
        ])
        if est_total:
            style += [
                ("SPAN", (0, rang), (1, rang)),
                # Un total reste avec la dernière ligne de son organisme.
                ("NOSPLIT", (0, rang - 1), (-1, rang)),
                ("BACKGROUND", (0, rang), (-1, rang), colors.HexColor("#EDEDED")),
                ("FONT", (0, rang), (-1, rang), "Helvetica-Bold", 7),
                ("BOX", (0, rang), (-1, rang), 0.8, colors.black),
            ]
    utile = largeur - 2 * marge
    colonnes = [20 * mm, 13 * mm, 19 * mm, 13 * mm, 19 * mm, 14 * mm, 19 * mm]
    table = LongTable(donnees, colWidths=[utile - sum(colonnes), *colonnes], repeatRows=2)
    table.setStyle(TableStyle(style))

    sortie = io.BytesIO()
    SimpleDocTemplate(
        sortie, pagesize=A4, leftMargin=marge, rightMargin=marge, topMargin=marge + bandeau + 5 * mm,
        bottomMargin=marge, title=" - ".join(p for p in (_titre(period), societe.get("company_name")) if p),
    ).build(
        [table, Spacer(1, 3 * mm), *(Paragraph(escape(t), normal) for t in _pied(tableau))],
        onFirstPage=entete, onLaterPages=entete,
    )
    return sortie.getvalue()


COLONNES_EXPERT = ("Code", "Libellé", "Nb salariés", "Base", "Taux", "Montant", "Code DUCS")
_MOIS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
         "septembre", "octobre", "novembre", "décembre")


def ecrire_tableau_expert_comptable(
    ws: Worksheet,
    tableau: TableauDesCharges,
    period: str,
    societe: Optional[Dict[str, Any]] = None,
    maintenant: Optional[datetime] = None,
) -> None:
    """Feuille au format de l'expert-comptable (domain/tableau_expert_comptable).

    Elle commence par la ligne des colonnes : le PDF tiré de l'Excel prend la
    première ligne pour en-tête, et son titre porte déjà la société et le mois.
    La société, le mois et la date d'édition ferment le tableau.
    """
    from app.modules.exports.domain.tableau_expert_comptable import code_ducs

    societe = societe or {}
    maintenant = maintenant or _maintenant()
    annee, mois = period.split("-")
    gras = Font(bold=True)

    for col, entete in enumerate(COLONNES_EXPERT, start=1):
        c = ws.cell(row=1, column=col, value=entete)
        c.font = gras
        c.alignment = Alignment(horizontal="center", wrap_text=True)
        c.border = Border(bottom=TRAIT)

    ligne = 2

    def _ligne_grise(texte: str, montant: float) -> None:
        nonlocal ligne
        ws.cell(row=ligne, column=2, value=texte)
        c = ws.cell(row=ligne, column=6, value=montant)
        c.number_format = FORMAT_MONTANT
        for col in range(1, 8):
            ws.cell(row=ligne, column=col).fill = GRIS
            ws.cell(row=ligne, column=col).font = gras
        ligne += 1

    for section in tableau.sections:
        lignes = section.lignes
        if section.organisme == ORGANISME_DGFIP and lignes:
            # Une seule ligne d'impôt à la source, comme le modèle de l'expert-comptable.
            lignes = [LigneDeCharge(
                code="", libelle="Impôt sur le revenu prélevé à la source - PAS",
                base=round(sum(l.base for l in lignes), 2),
                montant_salarial=round(sum(l.montant_salarial for l in lignes), 2),
                nb_salaries=sum(l.nb_salaries for l in lignes),
            )]
        for l in lignes:
            ws.cell(row=ligne, column=1, value=l.code or None)
            ws.cell(row=ligne, column=2, value=l.libelle)
            ws.cell(row=ligne, column=3, value=l.nb_salaries or None)
            base = ws.cell(row=ligne, column=4, value=l.base or None)
            base.number_format = FORMAT_MONTANT
            taux = ws.cell(row=ligne, column=5, value=l.taux_total)
            taux.number_format = FORMAT_TAUX
            montant = ws.cell(row=ligne, column=6, value=l.montant_total)
            montant.number_format = FORMAT_MONTANT
            ws.cell(row=ligne, column=7, value=code_ducs(l, section.organisme) or None)
            ligne += 1
        # En capitales : le PDF met en gras une ligne de total écrite ainsi.
        _ligne_grise(f"{section.libelle.upper()} - {mois}/{annee}", section.total)
    _ligne_grise("Total des charges", tableau.total)

    nom = societe.get("company_name") or ""
    titre = f"Tableau des charges {_MOIS[int(mois) - 1]} {annee}"
    ws.cell(row=ligne + 1, column=2,
            value=" — ".join(p for p in (nom, titre, f"édité le {maintenant:%d/%m/%Y}") if p))

    for col, largeur in zip("ABCDEFG", (10, 46, 9, 13, 10, 13, 11)):
        ws.column_dimensions[col].width = largeur
    ws.freeze_panes = "A2"
    ws.page_setup.orientation = "portrait"
    ws.page_setup.fitToWidth = 1
