"""La fiche d'entretien en PDF : lignes gardées, un seul document à la signature."""

from __future__ import annotations

import io
from unittest.mock import MagicMock

import pytest
import pdfplumber

from app.modules.annual_reviews.application import commands
from app.modules.annual_reviews.infrastructure.mappers import row_to_annual_review_read
from app.modules.annual_reviews.infrastructure.pdf_generator import (
    generate_annual_review_pdf,
)

pytestmark = pytest.mark.unit

SALARIE = {
    "first_name": "Camille",
    "last_name": "EXEMPLE",
    "job_title": "Opérateur",
    "hire_date": "2020-01-06",
    "email": "camille@exemple.test",
}
ENTRETIEN = {
    "id": "r",
    "company_id": "soc",
    "employee_id": "e",
    "status": "cloture",
    "year": 2026,
    "interview_type": "annual_performance",
    "meeting_report": "MISSIONS\n\nAutonomie\nRéponse (A / B / C) : B\nDélai < 2 jours & qualité",
    "training_needs": "Habilitation électrique",
}


def _lignes(pdf: bytes) -> list[str]:
    with pdfplumber.open(io.BytesIO(pdf)) as document:
        texte = "\n".join(p.extract_text() for p in document.pages)
    return [ligne.replace("\u00a0", " ").strip() for ligne in texte.splitlines()]


def test_le_compte_rendu_garde_ses_lignes_et_ses_signes():
    lignes = _lignes(generate_annual_review_pdf(ENTRETIEN, SALARIE, {}))
    assert "Autonomie" in lignes
    assert "Réponse (A / B / C) : B" in lignes
    assert "Délai < 2 jours & qualité" in lignes


def test_la_ponctuation_ne_part_pas_seule_a_la_ligne():
    """« … hebdomadaire obligatoires ? » : le « ? » tombait seul sur sa ligne."""
    question = (
        "Avez-vous la possibilité de respecter vos temps de repos quotidien et "
        "hebdomadaire obligatoires ?"
    )
    fiche = {**ENTRETIEN, "meeting_report": question + "\n\n\n\nOui"}
    lignes = _lignes(generate_annual_review_pdf(fiche, SALARIE, {}))
    assert "?" not in lignes
    assert any(ligne.endswith("obligatoires ?") for ligne in lignes)


def test_l_en_tete_dit_le_type_l_embauche_et_l_annee():
    lignes = _lignes(generate_annual_review_pdf(ENTRETIEN, SALARIE, {}))
    assert "ENTRETIEN ANNUEL" in lignes
    assert any(ligne.startswith("Date d'embauche : 6 janvier 2020") for ligne in lignes)
    assert "Année de l'entretien : 2026" in lignes


def test_le_signataire_s_affiche_sans_balise():
    societe = {"nom_signataire_rh": "Dominique EXEMPLE", "qualite_signataire_rh": "RH"}
    texte = "\n".join(_lignes(generate_annual_review_pdf(ENTRETIEN, SALARIE, societe)))
    assert "Dominique EXEMPLE" in texte
    assert "<" not in texte.replace("Délai < 2 jours", "")


def test_le_document_signe_porte_toute_la_fiche(monkeypatch):
    """Les besoins de formation, l'évolution et la note manquaient au document signé."""
    from app.services import yousign_service as module

    envoi = MagicMock(return_value={"procedure_id": "p"})
    monkeypatch.setattr(module.yousign_service, "create_signature_request", envoi)
    repo = MagicMock()
    repo.get_by_id.return_value = dict(ENTRETIEN)
    repo.get_employee_by_id.return_value = dict(SALARIE)
    repo.get_company_by_id.return_value = {}
    commands.send_annual_review_for_signature("r", "soc", None, 15, repo)
    lignes = _lignes(envoi.call_args.kwargs["document_content"])
    assert "Habilitation électrique" in lignes


def test_les_notes_internes_ne_sortent_pas_de_la_rh():
    """Le champ dit « internes, le salarié ne les voit pas » : ni PDF, ni salarié."""
    ligne = {
        **ENTRETIEN,
        "rh_notes": "À surveiller",
        "created_at": "2026-12-01T09:00:00",
        "updated_at": "2026-12-01T09:00:00",
    }
    assert "surveiller" not in " ".join(
        _lignes(generate_annual_review_pdf(ligne, SALARIE, {}))
    )
    assert row_to_annual_review_read(ligne).rh_notes == "À surveiller"
    assert row_to_annual_review_read(ligne, pour_salarie=True).rh_notes is None
