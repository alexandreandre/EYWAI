-- Entretiens : la base accepte les types d'entretien et de réponse que l'écran propose.
-- Avant, la base refusait « cadres » et « forfait jours », et cinq des sept types de
-- réponse de l'écran : aucun modèle d'entretien ne pouvait s'enregistrer.
-- Les anciennes valeurs restent acceptées ; aucune ligne n'est modifiée. Idempotente.


alter table public.interview_templates
  drop constraint if exists interview_templates_interview_type_check;
alter table public.interview_templates
  add constraint interview_templates_interview_type_check check (interview_type in (
    'annual_performance', 'professional_2ans', 'competency_6ans', 'return_absence',
    'mid_year', 'other', 'annual_cadres', 'annual_forfait_jour'));

alter table public.annual_reviews
  drop constraint if exists annual_reviews_interview_type_check;
alter table public.annual_reviews
  add constraint annual_reviews_interview_type_check check (interview_type in (
    'annual_performance', 'professional_2ans', 'competency_6ans', 'return_absence',
    'mid_year', 'other', 'annual_cadres', 'annual_forfait_jour'));

alter table public.interview_template_questions
  drop constraint if exists interview_template_questions_question_type_check;
alter table public.interview_template_questions
  add constraint interview_template_questions_question_type_check check (question_type in (
    'text', 'rating_5', 'yes_no', 'date', 'select',
    'textarea', 'number', 'boolean', 'single_select', 'multi_select'));

-- Réunions du CSE : l'écran propose « Archiver », la base le refusait.
alter table public.cse_meetings
  drop constraint if exists cse_meetings_status_check;
alter table public.cse_meetings
  add constraint cse_meetings_status_check check (status in (
    'a_venir', 'en_cours', 'terminee', 'archivee'));
