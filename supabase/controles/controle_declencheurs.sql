-- Contrôle du schéma : chaque déclencheur s'exécute sur sa table.
--
-- Pourquoi : le 03/12, « Modifier l'avance » a échoué au premier clic réel
-- (42703, record "new" has no field "updated_at"). La table des versements
-- d'avance portait depuis l'origine un déclencheur qui écrit une colonne
-- qu'elle n'avait pas. Les tests unitaires tournent sur une fausse base, les
-- tests de bout en bout n'écrivent pas dans la vraie paie : personne n'avait
-- jamais exécuté ce déclencheur. Ce contrôle l'exécute à chaque déploiement.
--
-- Deux passes, sur toutes les tables du schéma public :
-- 1. Lecture : chaque NEW.x ou OLD.x d'une fonction de déclencheur PL/pgSQL
--    désigne une colonne de la table qui porte le déclencheur. Couvre aussi
--    les déclencheurs d'insertion et les tables vides.
-- 2. Essai : sur chaque table qui a un déclencheur de modification, une ligne
--    est modifiée à l'identique (colonne = colonne), donc ses déclencheurs
--    s'exécutent pour de vrai, puis l'essai est annulé aussitôt. Attrape ce que
--    la lecture ne voit pas (colonne d'une autre table, fonction disparue).
--
-- Rien n'est écrit : chaque essai est annulé dans son bloc (exception
-- sentinelle MRT01), et le tout tourne dans une transaction terminée par
-- ROLLBACK. Si une extension agissant hors transaction (http, dblink) est
-- installée, l'essai est sauté et dit. Une ligne verrouillée par un
-- utilisateur n'est pas attendue plus de 2 s : elle est sautée et dite.
-- Déclencheurs désactivés ignorés ; commentaires et chaînes retirés avant la
-- lecture ; colonnes des déclencheurs « UPDATE OF » posées à l'essai.
--
-- Défaut (bloque le déploiement) : colonne absente, erreur de schéma à
-- l'essai (classes SQLSTATE 42, 2F, 39, 0A, 09, hors 42501 et 42704), ou
-- aucune table essayée alors qu'il y en avait. Avis (n'en bloque pas) : refus
-- d'une garde métier (raise exception, contrainte), qui dépend de la ligne
-- essayée et non du schéma ; droits ou réglage de session posés par l'API.
--
-- Le corps est dans controle_declencheurs_bloc.sql, joué aussi dans la
-- transaction de chaque migration (un défaut l'annule).
--
-- Lancement : psql "$URL" --set ON_ERROR_STOP=1 -f supabase/controles/controle_declencheurs.sql
-- Essai du contrôle lui-même : supabase/controles/essai_controle_declencheurs.sh

\set ON_ERROR_STOP on

begin;
\ir controle_declencheurs_bloc.sql
rollback;
