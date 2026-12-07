-- Type d'absence « Absence payée accordée par l'entreprise » (ABS-PAYEE,
-- appel du 03/12 : décès d'un grand-parent chez Zone 404).
-- Migration seule, comme pour 'jtc' et 'repos_senior' : PostgreSQL interdit
-- d'utiliser une valeur d'enum dans la transaction qui l'ajoute.
--
-- Hors événements légaux (le décès d'un grand-parent n'en est pas un,
-- C. trav. L3142-1) : la validation écrit au calendrier le type de jour
-- « absence_payee », que la paie paie comme un jour travaillé. La pose au
-- calendrier n'a pas besoin de cette migration (type de jour libre) ; la
-- demande d'absence, si.

ALTER TYPE public.absence_type ADD VALUE IF NOT EXISTS 'absence_payee';
