"""Schémas interview_templates."""

from .requests import (
    InterviewTemplateCreate,
    InterviewTemplateUpdate,
    ModelesFournisAjout,
    TemplateQuestionCreate,
    TemplateSectionCreate,
)
from .responses import (
    InterviewTemplate,
    ModeleFourniRead,
    TemplateQuestion,
    TemplateSection,
)

__all__ = [
    "InterviewTemplate",
    "InterviewTemplateCreate",
    "InterviewTemplateUpdate",
    "ModeleFourniRead",
    "ModelesFournisAjout",
    "TemplateQuestion",
    "TemplateQuestionCreate",
    "TemplateSection",
    "TemplateSectionCreate",
]
