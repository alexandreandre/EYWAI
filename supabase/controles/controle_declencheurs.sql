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
-- ROLLBACK. Aucune extension réseau (pg_net, http) n'est installée sur la
-- base : un déclencheur ne peut rien envoyer au dehors. Une ligne verrouillée
-- par un utilisateur n'est pas attendue plus de 2 s : elle est sautée et dite.
--
-- Défaut (bloque le déploiement) : colonne absente, ou erreur de schéma à
-- l'essai (classes SQLSTATE 42, 2F, 39, 0A). Avis (n'en bloque pas) : un refus
-- métier d'une garde (raise exception, contrainte), qui dépend de la ligne
-- essayée et non du schéma.
--
-- Lancement : psql "$URL" --set ON_ERROR_STOP=1 -f supabase/controles/controle_declencheurs.sql
-- Essai du contrôle lui-même : supabase/controles/essai_controle_declencheurs.sh

\set ON_ERROR_STOP on

begin;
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
begin
    -- 1. Lecture des fonctions de déclencheur.
    for r in
        with declencheurs as (
            select c.oid as relid, c.relname, t.tgname, p.proname, p.prosrc
            from pg_trigger t
            join pg_class c on c.oid = t.tgrelid
            join pg_namespace ns on ns.oid = c.relnamespace and ns.nspname = 'public'
            join pg_proc p on p.oid = t.tgfoid
            join pg_language l on l.oid = p.prolang and l.lanname = 'plpgsql'
            where not t.tgisinternal
        ), references_ as (
            select distinct d.relid, d.relname, d.tgname, d.proname,
                   upper(m[1]) as cote,
                   lower(trim(both '"' from m[2])) as colonne
            from declencheurs d,
                 regexp_matches(d.prosrc, '\m(new|old)\.("?[A-Za-z_][A-Za-z0-9_]*"?)', 'gi') as m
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

    -- 2. Essai, annulé, sur chaque table qui a un déclencheur de modification.
    for r in
        select c.relname,
               (select a.attname from pg_attribute a
                where a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped
                  and a.attgenerated = '' and a.attidentity <> 'a'
                order by a.attnum limit 1) as colonne
        from pg_class c
        join pg_namespace ns on ns.oid = c.relnamespace and ns.nspname = 'public'
        where c.relkind in ('r', 'p')
          and exists (
              select 1 from pg_trigger t
              where t.tgrelid = c.oid and not t.tgisinternal
                and (t.tgtype & 16) <> 0            -- déclenché par UPDATE
          )
        order by c.relname
    loop
        continue when r.colonne is null;
        n := 0;
        begin
            execute format(
                'update public.%I set %I = %I where ctid = (select ctid from public.%I limit 1)',
                r.relname, r.colonne, r.colonne, r.relname);
            get diagnostics n = row_count;
            raise exception using errcode = 'MRT01', message = 'essai annulé';
        exception
            when lock_not_available then
                avis := avis || format('%s : ligne verrouillée par un utilisateur, non essayée', r.relname);
            when others then
                if sqlstate = 'MRT01' then
                    if n = 0 then vides := vides + 1; else essayees := essayees + 1; end if;
                elsif left(sqlstate, 2) in ('42', '2F', '39', '0A') then
                    defauts := defauts || format(
                        '%s : modifier une ligne échoue (%s) : %s', r.relname, sqlstate, sqlerrm);
                else
                    avis := avis || format(
                        '%s : modification refusée par une garde (%s) : %s', r.relname, sqlstate, sqlerrm);
                end if;
        end;
    end loop;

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

rollback;
