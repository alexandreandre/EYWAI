-- Corps du contrôle des déclencheurs, sans transaction propre.
--
-- Joué de deux façons (voir controle_declencheurs.sql pour le pourquoi) :
-- - seul, par controle_declencheurs.sql, entre BEGIN et ROLLBACK ;
-- - dans la transaction d'une migration (deploy-test-env.yml, job migrate,
--   psql --single-transaction) : un défaut annule la migration, et un
--   déclencheur fautif n'atteint jamais la vraie paie.
-- Chaque essai d'écriture est annulé dans son bloc (exception sentinelle
-- MRT01) : dans les deux cas, rien de ce contrôle n'est écrit.

set local lock_timeout = '2s';
set local statement_timeout = '5min';

do $controle$
declare
    r record;
    n bigint;
    defauts text[] := '{}';
    avis text[] := '{}';
    essayees int := 0;
    vides int := 0;
    non_essayees int := 0;
    externes text;
begin
    -- 1. Lecture : chaque NEW.x / OLD.x d'une fonction de déclencheur PL/pgSQL
    --    actif désigne une colonne de sa table. Commentaires et chaînes retirés.
    for r in
        with declencheurs as (
            select c.oid as relid, c.relname, t.tgname, p.proname,
                   regexp_replace(
                       regexp_replace(
                           regexp_replace(p.prosrc, '/\*.*?\*/', '', 'g'),
                           '--[^\n]*', '', 'g'),
                       '''([^'']|'''')*''', '''''', 'g') as corps
            from pg_trigger t
            join pg_class c on c.oid = t.tgrelid
            join pg_namespace ns on ns.oid = c.relnamespace and ns.nspname = 'public'
            join pg_proc p on p.oid = t.tgfoid
            join pg_language l on l.oid = p.prolang and l.lanname = 'plpgsql'
            where not t.tgisinternal and t.tgenabled <> 'D'
        ), references_ as (
            select distinct d.relid, d.relname, d.tgname, d.proname,
                   upper(m[1]) as cote,
                   case when left(m[2], 1) = '"' then trim(both '"' from m[2]) else lower(m[2]) end as colonne
            from declencheurs d,
                 regexp_matches(d.corps, '\m(new|old)\.("[^"]+"|[A-Za-z_][A-Za-z0-9_$]*)', 'gi') as m
        )
        select * from references_ ref
        where not exists (
            select 1 from pg_attribute a
            where a.attrelid = ref.relid and a.attname = ref.colonne
              and a.attnum > 0 and not a.attisdropped
        )
        order by ref.relname, ref.tgname, ref.colonne
    loop
        defauts := defauts || format(
            '%s : le déclencheur %s (fonction %s) utilise %s.%s, colonne absente de la table',
            r.relname, r.tgname, r.proname, r.cote, r.colonne);
    end loop;

    -- 2. Essai : sur chaque table qui a un déclencheur de modification actif,
    --    une ligne est modifiée à l'identique (sa première colonne, et chaque
    --    colonne d'un déclencheur « UPDATE OF »), puis l'essai est annulé.
    --    Une extension qui agit hors de la transaction (http, dblink) ferait
    --    sortir un effet de l'essai : la passe est alors sautée, et dite.
    select string_agg(extname, ', ') into externes
    from pg_extension where extname in ('http', 'dblink');
    if externes is not null then
        avis := avis || format('extension(s) %s installée(s) : essai des déclencheurs sauté, lecture seule faite', externes);
    else
        for r in
            select c.relname,
                   (select string_agg(format('%I = %I', a.attname, a.attname), ', ' order by a.attnum)
                    from pg_attribute a
                    where a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped
                      and a.attgenerated = '' and a.attidentity <> 'a'
                      and (a.attnum = (select min(b.attnum) from pg_attribute b
                                       where b.attrelid = c.oid and b.attnum > 0 and not b.attisdropped
                                         and b.attgenerated = '' and b.attidentity <> 'a')
                           or a.attnum in (select unnest(t.tgattr::int2[]) from pg_trigger t
                                           where t.tgrelid = c.oid and not t.tgisinternal
                                             and t.tgenabled <> 'D' and (t.tgtype & 16) <> 0))
                   ) as ensemble
            from pg_class c
            join pg_namespace ns on ns.oid = c.relnamespace and ns.nspname = 'public'
            where c.relkind in ('r', 'p')
              and exists (
                  select 1 from pg_trigger t
                  where t.tgrelid = c.oid and not t.tgisinternal and t.tgenabled <> 'D'
                    and (t.tgtype & 16) <> 0            -- déclenché par UPDATE
              )
            order by c.relname
        loop
            continue when r.ensemble is null;
            n := 0;
            begin
                execute format(
                    'update public.%I set %s where ctid = (select ctid from public.%I limit 1)',
                    r.relname, r.ensemble, r.relname);
                get diagnostics n = row_count;
                raise exception using errcode = 'MRT01', message = 'essai annulé';
            exception
                when lock_not_available then
                    non_essayees := non_essayees + 1;
                    avis := avis || format('%s : ligne verrouillée par un utilisateur, non essayée', r.relname);
                when others then
                    if sqlstate = 'MRT01' then
                        if n = 0 then vides := vides + 1; else essayees := essayees + 1; end if;
                    elsif sqlstate in ('42501', '42704') then
                        -- Droits du compte du contrôle, réglage de session posé
                        -- par l'API : ce n'est pas le schéma.
                        non_essayees := non_essayees + 1;
                        avis := avis || format('%s : essai refusé hors API (%s) : %s', r.relname, sqlstate, sqlerrm);
                    elsif left(sqlstate, 2) in ('42', '2F', '39', '0A', '09') then
                        defauts := defauts || format(
                            '%s : modifier une ligne échoue (%s) : %s', r.relname, sqlstate, sqlerrm);
                    else
                        non_essayees := non_essayees + 1;
                        avis := avis || format(
                            '%s : modification refusée par une garde (%s) : %s', r.relname, sqlstate, sqlerrm);
                    end if;
            end;
        end loop;
        if essayees = 0 and non_essayees > 0 then
            defauts := defauts || format(
                'aucun déclencheur n''a pu être essayé (%s table(s) refusée(s)) : le contrôle ne prouve rien', non_essayees);
        end if;
    end if;

    for i in 1 .. coalesce(array_length(avis, 1), 0) loop
        raise warning 'Avis : %', avis[i];
    end loop;
    raise notice 'Déclencheurs essayés sur % table(s) ; % table(s) vide(s), couvertes par la lecture seule.',
        essayees, vides;

    if coalesce(array_length(defauts, 1), 0) > 0 then
        raise exception E'Schéma : % défaut(s) de déclencheur. Une écriture réelle échouerait :\n%',
            array_length(defauts, 1), array_to_string(defauts, E'\n')
            using hint = 'Corriger par une migration (colonne manquante, déclencheur à retirer), passée avec ce déploiement.';
    end if;
    raise notice 'Schéma : aucun défaut de déclencheur.';
end
$controle$;
