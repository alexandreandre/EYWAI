-- Versements d'avance : la colonne que leur déclencheur écrit.
--
-- Depuis le schéma d'origine, salary_advance_payments porte le déclencheur
-- update_salary_advance_payments_updated_at (BEFORE UPDATE, fonction
-- update_updated_at_column, qui pose NEW.updated_at), sans avoir de colonne
-- updated_at. Tant que Martine ne faisait que créer et supprimer des
-- versements, rien ne le montrait. Depuis « Modifier l'avance » (02/12), le
-- versement suit le nouveau montant ou la nouvelle date : la première
-- modification réelle, le 03/12, a échoué (42703, record "new" has no field
-- "updated_at"). Rien n'avait été écrit : le versement passe avant l'avance.
--
-- Idempotente : relancée, elle ne fait rien.
alter table public.salary_advance_payments
  add column if not exists updated_at timestamptz not null default now();

comment on column public.salary_advance_payments.updated_at is
  'Dernière modification du versement (posée par le déclencheur update_salary_advance_payments_updated_at).';
