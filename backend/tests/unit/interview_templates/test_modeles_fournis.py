"""Les cinq modèles d'entretien prêts à l'emploi et leur ajout sans doublon."""

from __future__ import annotations

import re
from unittest.mock import MagicMock

import pytest
from postgrest.exceptions import APIError

from app.modules.interview_templates.application import commands, queries
from app.modules.interview_templates.domain.modeles_fournis import (
    MODELES_FOURNIS,
    modele_fourni,
    modeles_a_ajouter,
)
from app.modules.interview_templates.infrastructure import repository as repo_module
from app.modules.interview_templates.schemas.requests import (
    InterviewTemplateCreate,
    InterviewTemplateUpdate,
)

pytestmark = pytest.mark.unit


def _libelles(cle: str) -> list[str]:
    modele = modele_fourni(cle)
    assert modele is not None
    return [q.label for s in modele.contenu.sections for q in s.questions]


def test_cinq_modeles_un_par_type_d_entretien():
    """Un seul modèle actif par type : l'écran le choisit alors tout seul."""
    types = [m.contenu.interview_type for m in MODELES_FOURNIS]
    assert sorted(types) == [
        "annual_cadres",
        "annual_forfait_jour",
        "annual_performance",
        "competency_6ans",
        "return_absence",
    ]


def test_aucune_annee_dans_les_textes():
    for m in MODELES_FOURNIS:
        textes = [m.contenu.name, m.description, *_libelles(m.cle)]
        textes += [s.title for s in m.contenu.sections]
        assert not [t for t in textes if re.search(r"\b20\d\d\b", t)]


@pytest.mark.parametrize(
    ("cle", "notees"), [("annuel_collaborateur", 17), ("annuel_cadre", 24)]
)
def test_competences_notees_a_b_c(cle, notees):
    """7 compétences, 5 qualités, puis 5 critères d'encadrement ou 12 managériaux."""
    modele = modele_fourni(cle)
    questions = [q for s in modele.contenu.sections for q in s.questions]
    assert len([q for q in questions if q.options == ["A", "B", "C"]]) == notees


def test_les_positions_suivent_l_ordre():
    for m in MODELES_FOURNIS:
        assert [s.position for s in m.contenu.sections] == list(
            range(len(m.contenu.sections))
        )
        for s in m.contenu.sections:
            assert [q.position for q in s.questions] == list(range(len(s.questions)))


def test_forfait_jours_couvre_vie_personnelle_et_remuneration():
    """L. 3121-65 : charge, organisation, vie personnelle et rémunération."""
    textes = " ".join(_libelles("suivi_forfait_jours"))
    for sujet in ("charge", "organisation", "vie personnelle", "rémunération"):
        assert sujet in textes


def test_reprise_couvre_competences_formation_et_cpf():
    """L. 6315-1, I, 1°, 3° et 5°."""
    textes = " ".join(_libelles("retour_longue_absence"))
    for sujet in ("Compétences", "Besoins de formation", "CPF"):
        assert sujet in textes


def test_un_modele_deja_actif_n_est_plus_propose():
    restants = modeles_a_ajouter(["entretien  annuel COLLABORATEUR", "Autre trame"])
    assert "annuel_collaborateur" not in [m.cle for m in restants]
    assert len(restants) == len(MODELES_FOURNIS) - 1


def test_ajout_sans_doublon():
    repo = MagicMock()
    repo.active_names.return_value = ["Entretien annuel cadre"]
    commands.ajouter_modeles_fournis(
        "soc", ["annuel_cadre", "suivi_forfait_jours"], "u", repository=repo
    )
    crees = [c.args[1].name for c in repo.create.call_args_list]
    assert crees == ["Suivi annuel du forfait jours"]


def test_cle_inconnue_refusee_sans_rien_ecrire():
    repo = MagicMock()
    with pytest.raises(LookupError):
        commands.ajouter_modeles_fournis("soc", ["x"], "u", repository=repo)
    repo.create.assert_not_called()


def test_liste_des_modeles_proposes():
    repo = MagicMock()
    repo.active_names.return_value = []
    lus = queries.get_modeles_fournis("soc", repository=repo)
    assert [m.cle for m in lus] == [m.cle for m in MODELES_FOURNIS]
    assert all(m.nb_questions > 0 and m.description for m in lus)


class _Base:
    """Petite base en mémoire : dit ce qui est écrit, peut refuser une table."""

    def __init__(self, refuse: str | None = None):
        self.refuse = refuse
        self.gestes: list[tuple[str, str]] = []

    def table(self, nom: str):
        base = self

        class _T:
            def __init__(self):
                self.geste = "lire"

            def insert(self, _lignes):
                self.geste = "écrire"
                return self

            def delete(self):
                self.geste = "supprimer"
                return self

            def update(self, _v):
                self.geste = "modifier"
                return self

            def __getattr__(self, _nom):
                return lambda *a, **k: self

            def execute(self):
                if self.geste != "lire":
                    base.gestes.append((self.geste, nom))
                if self.geste == "écrire" and nom == base.refuse:
                    raise APIError(
                        {"code": "23514", "message": "check", "details": "", "hint": ""}
                    )
                return MagicMock(data=[{"id": "ancienne"}])

        return _T()


def test_creation_refusee_ne_laisse_pas_de_modele_vide(monkeypatch):
    base = _Base(refuse="interview_template_questions")
    monkeypatch.setattr(repo_module, "supabase", base)
    contenu = MODELES_FOURNIS[0].contenu
    with pytest.raises(ValueError, match="n'accepte pas encore"):
        repo_module.interview_template_repository.create("soc", contenu, "u")
    assert ("supprimer", "interview_template_sections") in base.gestes
    assert base.gestes[-1] == ("supprimer", "interview_templates")


def test_type_d_entretien_refuse_par_la_base_dit_quoi_faire(monkeypatch):
    monkeypatch.setattr(repo_module, "supabase", _Base(refuse="interview_templates"))
    with pytest.raises(ValueError, match="signalez-le au support"):
        repo_module.interview_template_repository.create(
            "soc", InterviewTemplateCreate(name="x", interview_type="annual_cadres"), "u"
        )


def test_modification_refusee_garde_les_anciennes_questions(monkeypatch):
    base = _Base(refuse="interview_template_sections")
    monkeypatch.setattr(repo_module, "supabase", base)
    repo = repo_module.SupabaseInterviewTemplateRepository()
    monkeypatch.setattr(repo, "get_by_id", lambda *_: MagicMock())
    sections = MODELES_FOURNIS[0].contenu.sections
    with pytest.raises(ValueError):
        repo.update("t", "soc", InterviewTemplateUpdate(name="N", sections=sections))
    assert base.gestes == [("écrire", "interview_template_sections")]
