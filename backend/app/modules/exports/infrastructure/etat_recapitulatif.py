"""État récapitulatif du mois : une ligne par bulletin, tous les salariés
(retour du 04/12/2026 : « édition récapitulative de tous les salariés
(horaires, salaire, primes) »).

Le journal de paie donne par salarié le brut, les charges, le net imposable,
l'impôt et le net ; il ne donne ni les heures, ni le salaire de base, ni les
primes. L'état les ajoute : heures du mois (contrat, travaillées, sup.,
complémentaires, absences, congés payés), salaire de base, une colonne par
prime, heures sup. et absences en montant, brut, cotisations salariales et
patronales, net imposable, impôt prélevé, net à payer.

Tout est lu sur les bulletins enregistrés (`detail_du_bulletin`, le même que
l'onglet « Détail ») : rien n'est recalculé. Une valeur que le bulletin n'a pas
reste vide, jamais 0. Une ligne de total en bas.
"""

from __future__ import annotations

import io
import re
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from app.modules.exports.infrastructure.fiche_individuelle_detail import (
    _rubrique_sans_dates,
)
from app.modules.exports.infrastructure.payslip_accounting_extract import (
    extract_cotisations_from_payslip,
    extract_pas_amount,
)
from app.modules.payroll.documents.detail_du_bulletin import heures_du_mois

STATUTS = {"valide": "validé", "brouillon": "brouillon"}

#: Colonnes d'identité et d'heures, avant le salaire.
COLONNES_DEBUT = [
    "Matricule",
    "Nom",
    "Prénom",
    "Bulletin",
    "Temps de travail",
    "Heures du contrat",
    "Heures travaillées",
    "Heures sup.",
    "Heures compl.",
    "Heures d'absence",
    "Heures de congés payés",
    "Salaire de base",
]
#: Après les primes : le reste du brut, puis le net.
COLONNES_FIN = [
    "Heures sup. et compl. (montant)",
    "Absences et congés (montant)",
    "Brut",
    "Cotisations salariales",
    "Cotisations patronales",
    "Net imposable",
    "Impôt prélevé à la source",
    "Net à payer",
]
COLONNES_HEURES = {
    "Heures du contrat",
    "Heures travaillées",
    "Heures sup.",
    "Heures compl.",
    "Heures d'absence",
    "Heures de congés payés",
}

#: Libellés de `heures_du_mois` → colonnes de l'état.
_HEURES = {
    "Heures du contrat (salaire de base)": "Heures du contrat",
    "Heures travaillées": "Heures travaillées",
    "Heures supplémentaires payées": "Heures sup.",
    "Heures complémentaires payées": "Heures compl.",
    "Heures d'absence retenues": "Heures d'absence",
    "Heures de congés payés": "Heures de congés payés",
}


def _nombre(valeur: Any) -> float | None:
    if valeur is None or isinstance(valeur, bool):
        return None
    try:
        return float(valeur)
    except (TypeError, ValueError):
        return None


def _plus(cumul: float | None, valeur: float | None) -> float | None:
    if valeur is None:
        return cumul
    return round((cumul or 0.0) + valeur, 2)


#: « Prime d'ancienneté (12 ans, 9,6 %) » : une colonne par prime, sans son détail.
_DETAIL_ENTRE_PARENTHESES = re.compile(r"\s*\([^()]*\)")


def rubrique_de_prime(libelle: str) -> str:
    """La rubrique d'une prime, sans détail entre parenthèses ni dates : une
    colonne par prime, pas une par salarié."""
    sans_detail = _DETAIL_ENTRE_PARENTHESES.sub("", str(libelle or "")).split(" (")[0].strip()
    return _rubrique_sans_dates(sans_detail) if sans_detail else _rubrique_sans_dates(libelle)


def _est_heures_sup(libelle: str) -> bool:
    return libelle.startswith(("Heures suppl.", "Heures complémentaires")) and "major" in libelle.lower()


def ligne_du_bulletin(employe: dict[str, Any], bulletin: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """(ligne de l'état, primes du bulletin dans leur ordre)."""
    donnees = bulletin.get("payslip_data") or {}
    forfait = bool(donnees.get("forfait_jours_annuel"))
    ligne: dict[str, Any] = {
        "Matricule": employe.get("matricule") or "",
        "Nom": str(employe.get("last_name") or "").upper(),
        "Prénom": employe.get("first_name") or "",
        "Bulletin": "repris" if bulletin.get("origine") == "importe" else STATUTS.get(
            str(bulletin.get("status") or "brouillon"), str(bulletin.get("status") or "")
        ),
        "Temps de travail": "forfait jours" if forfait else "heures",
    }
    for heure in heures_du_mois(donnees):
        colonne = _HEURES.get(heure["libelle"])
        if colonne:
            ligne[colonne] = heure["valeur"]

    primes: list[str] = []
    base = heures_sup = None
    for source in donnees.get("calcul_du_brut") or []:
        if not isinstance(source, dict) or source.get("is_sous_total") or source.get("is_informative"):
            continue
        libelle = str(source.get("libelle") or "").strip()
        montant = None
        if source.get("gain") is not None or source.get("perte") is not None:
            montant = (_nombre(source.get("gain")) or 0.0) - (_nombre(source.get("perte")) or 0.0)
        if libelle.lower().startswith("salaire de base"):
            base = _plus(base, montant)
        elif _est_heures_sup(libelle):
            heures_sup = _plus(heures_sup, montant)
        elif libelle.startswith(("Absence", "Abs.")):
            ligne["Absences et congés (montant)"] = _plus(ligne.get("Absences et congés (montant)"), montant)
        else:
            rubrique = rubrique_de_prime(libelle)
            if rubrique not in primes:
                primes.append(rubrique)
            ligne[rubrique] = _plus(ligne.get(rubrique), montant)
    for cle in ("details_conges", "details_absences"):
        for source in donnees.get(cle) or []:
            if not isinstance(source, dict):
                continue
            if source.get("gain") is None and source.get("perte") is None:
                continue
            montant = (_nombre(source.get("gain")) or 0.0) - (_nombre(source.get("perte")) or 0.0)
            ligne["Absences et congés (montant)"] = _plus(ligne.get("Absences et congés (montant)"), montant)
    ligne["Salaire de base"] = base
    ligne["Heures sup. et compl. (montant)"] = heures_sup

    synthese = donnees.get("synthese_net") if isinstance(donnees.get("synthese_net"), dict) else {}
    structure = donnees.get("structure_cotisations") if isinstance(donnees.get("structure_cotisations"), dict) else {}
    salariales = patronales = None
    if structure:
        salariales, patronales, _, _ = extract_cotisations_from_payslip(donnees)
    a_un_impot = isinstance(synthese.get("impot_prelevement_a_la_source"), dict) or (
        "impot_preleve_a_la_source" in synthese
    )
    ligne.update(
        {
            "Brut": _nombre(donnees.get("salaire_brut")),
            "Cotisations salariales": _nombre(salariales),
            "Cotisations patronales": _nombre(patronales),
            "Net imposable": _nombre(synthese.get("net_imposable")),
            "Impôt prélevé à la source": extract_pas_amount(synthese) if a_un_impot else None,
            "Net à payer": _nombre(donnees.get("net_a_payer")),
        }
    )
    return ligne, primes


def etat_recapitulatif(
    bulletins: list[tuple[dict[str, Any], dict[str, Any]]],
) -> tuple[list[str], list[dict[str, Any]]]:
    """(colonnes, lignes) : une ligne par bulletin, triée par nom, et le total."""
    lignes: list[dict[str, Any]] = []
    primes: list[str] = []
    for employe, bulletin in bulletins:
        ligne, siennes = ligne_du_bulletin(employe, bulletin)
        lignes.append(ligne)
        primes += [p for p in siennes if p not in primes]
    lignes.sort(key=lambda l: (str(l["Nom"]), str(l["Prénom"])))
    colonnes = [*COLONNES_DEBUT, *primes, *COLONNES_FIN]
    nombre = len(lignes)
    total: dict[str, Any] = {"Matricule": "TOTAL", "Nom": f"{nombre} bulletin{'s' if nombre > 1 else ''}"}
    for colonne in colonnes[COLONNES_DEBUT.index("Heures du contrat"):]:
        valeurs = [l.get(colonne) for l in lignes if isinstance(l.get(colonne), (int, float))]
        total[colonne] = round(sum(valeurs), 2) if valeurs else None
    return colonnes, [*lignes, total] if lignes else []


def primes_de_l_etat(colonnes: list[str]) -> list[str]:
    """Les colonnes de primes : entre les colonnes fixes."""
    return colonnes[len(COLONNES_DEBUT) : len(colonnes) - len(COLONNES_FIN)]


_ENTETE = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
_TOTAL = PatternFill(start_color="DCE6F1", end_color="DCE6F1", fill_type="solid")


def etat_en_xlsx(titre: str, colonnes: list[str], lignes: list[dict[str, Any]], notes: list[str]) -> bytes:
    classeur = Workbook()
    feuille = classeur.active
    feuille.title = "État récapitulatif"
    for numero, texte in enumerate(colonnes, start=1):
        cellule = feuille.cell(row=1, column=numero, value=texte)
        cellule.fill = _ENTETE
        cellule.font = Font(bold=True, color="FFFFFF")
    for rang, donnees in enumerate(lignes, start=2):
        est_total = donnees.get("Matricule") == "TOTAL"
        for numero, colonne in enumerate(colonnes, start=1):
            valeur = donnees.get(colonne)
            cellule = feuille.cell(row=rang, column=numero, value=valeur)
            if isinstance(valeur, float):
                cellule.number_format = "0.00" if colonne in COLONNES_HEURES else "#,##0.00"
            if est_total:
                cellule.font = Font(bold=True)
                cellule.fill = _TOTAL
    feuille.freeze_panes = "D2"
    if lignes:
        feuille.auto_filter.ref = f"A1:{get_column_letter(len(colonnes))}{len(lignes)}"
    for numero, colonne in enumerate(colonnes, start=1):
        feuille.column_dimensions[get_column_letter(numero)].width = 22 if colonne in ("Nom", "Prénom") else 15
    if notes:
        notes_feuille = classeur.create_sheet("Notes")
        notes_feuille.append([titre])
        for note in notes:
            notes_feuille.append([note])
        notes_feuille.column_dimensions["A"].width = 120
    sortie = io.BytesIO()
    classeur.save(sortie)
    return sortie.getvalue()


NOTES = [
    "Lu sur les bulletins enregistrés dans Martine ; rien n'est recalculé. Case vide : le bulletin n'a pas la valeur.",
    "Heures travaillées : heures du contrat moins les absences et les congés payés du mois ; heures sup. à part.",
    "Primes : une colonne par rubrique du brut autre que le salaire de base, les heures sup. et les absences.",
    "Absences et congés (montant) : retenues d'absence et indemnités de congés payés, en net (signe moins : retenue).",
]


#: Le PDF tient sur une page en largeur : les primes y sont totalisées, leur
#: détail suit dans une seconde partie (une ligne par salarié et par prime).
COLONNES_PDF = [
    "Salarié",
    "Heures du contrat",
    "Heures travaillées",
    "Heures sup.",
    "Heures compl.",
    "Heures d'absence",
    "Heures de congés payés",
    "Salaire de base",
    "Primes",
    "Heures sup. et compl. (montant)",
    "Absences et congés (montant)",
    "Brut",
    "Cotisations salariales",
    "Cotisations patronales",
    "Net imposable",
    "Impôt prélevé à la source",
    "Net à payer",
]


def etat_en_pdf(titre: str, colonnes: list[str], lignes: list[dict[str, Any]], notes: list[str]) -> bytes:
    from app.shared.utils.export_pdf import xlsx_en_pdf

    primes = primes_de_l_etat(colonnes)
    classeur = Workbook()
    synthese = classeur.active
    synthese.title = "Par salarié"
    synthese.append(COLONNES_PDF)
    detail: list[list[Any]] = []
    for ligne in lignes:
        salarie = (
            f"TOTAL — {ligne.get('Nom')}"
            if ligne.get("Matricule") == "TOTAL"
            else f"{ligne.get('Nom')} {ligne.get('Prénom')}".strip()
        )
        montants = [ligne.get(p) for p in primes if isinstance(ligne.get(p), (int, float))]
        valeurs = {**ligne, "Salarié": salarie, "Primes": round(sum(montants), 2) if montants else None}
        synthese.append([valeurs.get(c) for c in COLONNES_PDF])
        if ligne.get("Matricule") != "TOTAL":
            detail += [[salarie, p, ligne.get(p)] for p in primes if ligne.get(p) is not None]
    if detail:
        feuille = classeur.create_sheet("Primes par salarié")
        feuille.append(["Salarié", "Prime", "Montant"])
        for rang in detail:
            feuille.append(rang)
    feuille_notes = classeur.create_sheet("Notes")
    feuille_notes.append(["Note"])
    for note in notes:
        feuille_notes.append([note])
    sortie = io.BytesIO()
    classeur.save(sortie)
    return xlsx_en_pdf(sortie.getvalue(), titre)
