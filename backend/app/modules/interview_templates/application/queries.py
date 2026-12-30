"""Queries applicatives interview_templates."""

from typing import List

from app.modules.interview_templates.domain.modeles_fournis import modeles_a_ajouter
from app.modules.interview_templates.infrastructure.repository import (
    SupabaseInterviewTemplateRepository,
    interview_template_repository,
)
from app.modules.interview_templates.schemas.responses import (
    InterviewTemplate,
    ModeleFourniRead,
)


def get_templates(
    company_id: str,
    repository: SupabaseInterviewTemplateRepository | None = None,
) -> List[InterviewTemplate]:
    """Liste les modèles de trames de l'entreprise."""
    repo = repository or interview_template_repository
    return repo.get_all(company_id)


def get_template(
    template_id: str,
    company_id: str,
    repository: SupabaseInterviewTemplateRepository | None = None,
) -> InterviewTemplate | None:
    """Détail d'un modèle."""
    repo = repository or interview_template_repository
    return repo.get_by_id(template_id, company_id)


def get_modeles_fournis(
    company_id: str,
    repository: SupabaseInterviewTemplateRepository | None = None,
) -> List[ModeleFourniRead]:
    """Les modèles prêts à l'emploi que la société n'a pas encore."""
    repo = repository or interview_template_repository
    return [
        ModeleFourniRead(
            cle=m.cle,
            name=m.contenu.name,
            description=m.description,
            interview_type=m.contenu.interview_type,
            nb_questions=sum(len(s.questions) for s in m.contenu.sections),
        )
        for m in modeles_a_ajouter(repo.active_names(company_id))
    ]
