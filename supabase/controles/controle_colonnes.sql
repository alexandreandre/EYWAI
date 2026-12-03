-- Contrôle du schéma : les colonnes que les tests unitaires croient réelles le sont.
--
-- La base en mémoire des tests unitaires (backend/tests/unit/base_en_memoire.py)
-- refuse toute écriture d'une colonne absente de
-- backend/tests/fixtures/schema_colonnes.json. Si ce fichier annonçait une
-- colonne que la vraie base n'a pas (colonne ajoutée au fichier, migration
-- oubliée), les tests passeraient et le premier vrai clic casserait, comme le
-- 03/12. Ce contrôle refuse donc le déploiement tant qu'une colonne du fichier
-- manque à la base, après la migration du déploiement. Lecture seule.
--
-- Lancement : psql "$URL" --set ON_ERROR_STOP=1 \
--   -v colonnes="$(cat backend/tests/fixtures/schema_colonnes.json)" \
--   -f supabase/controles/controle_colonnes.sql

\set ON_ERROR_STOP on

with annoncees as (
    select t.key as table_name, c.value #>> '{}' as column_name
    from jsonb_each(:'colonnes'::jsonb) as t, jsonb_array_elements(t.value) as c
), absentes as (
    select a.table_name, a.column_name
    from annoncees a
    where not exists (
        select 1 from information_schema.columns r
        where r.table_schema = 'public'
          and r.table_name = a.table_name
          and r.column_name = a.column_name
    )
)
select count(*) > 0 as defaut,
       coalesce(string_agg(table_name || '.' || column_name, ', ' order by table_name, column_name), '') as liste,
       (select count(*) from annoncees) as nombre
from absentes
\gset

\if :defaut
    select set_config('controle.colonnes_absentes', :'liste', false);
    do $$
    begin
        raise exception 'Colonnes annoncées par backend/tests/fixtures/schema_colonnes.json mais absentes de la base : %',
            current_setting('controle.colonnes_absentes')
            using hint = 'Envoyer la migration qui les crée avec ce déploiement, ou rafraîchir le fichier (backend/scripts/rafraichir_schema_colonnes.py).';
    end $$;
\else
    \echo 'Colonnes : les' :nombre 'colonnes annoncées aux tests unitaires existent dans la base.'
\endif
