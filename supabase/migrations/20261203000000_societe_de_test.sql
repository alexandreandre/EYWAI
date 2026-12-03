-- Sociétés de test : des sociétés fictives où un expert-comptable ou la RH essaie Martine
-- (dépôt de DSN, paies d'essai) sans rien mêler aux vraies sociétés. Jusqu'ici, rien ne
-- les distinguait d'une vraie société.
--
-- 1. La marque `societe_de_test`, et le compte qui a créé la société en libre-service
--    (`societe_de_test_creee_par`). Ce compte porte la limite de cinq sociétés de test par
--    compte et le droit de suppression. Il est vide pour les sociétés créées par nos
--    scripts.
-- 2. Le SIRET n'est unique qu'entre vraies sociétés : un dépôt DSN dans une société de
--    test lui donne le SIRET réel de la DSN, et la vraie société doit pouvoir exister ou
--    être créée à côté. L'unicité devient un index unique partiel. Aucun upsert du code
--    ne s'appuie sur la contrainte (aucun `on_conflict="siret"`, relu le 02/12).
-- 3. La marque se pose à la création seulement (INSERT). Un UPDATE qui la pose est refusé,
--    sauf pour cette migration (réglage de session `martine.marquer_societes_de_test`).
--    Et jamais sur une société dont une DSN a réellement été envoyée : statut sent,
--    acknowledged (accusé ou dépôt manuel confirmé) ou rejected, ou une date d'envoi.
-- 4. La garde inverse : aucune DSN d'une société de test n'est notée envoyée. Le serveur
--    refuse déjà ces gestes (backend/app/modules/net_entreprises) ; la base tient les deux
--    sens.
-- 5. `supprimer_societe_de_test(company_id)` : la suppression d'une société de test vide,
--    en une transaction, jusqu'au bout (profils détachés, tickets de support, tables sans
--    clé étrangère, lots de dépôt DSN qui ne visent qu'elle). Exécutable par service_role
--    seulement.
-- 6. La marque posée sur les trois sociétés de test créées à la main sur la base de test,
--    par leur identifiant. Sur une base où elles n'existent pas, la mise à jour ne touche
--    rien.
--
-- Idempotente : se rejoue sans effet. Ne modifie aucune donnée hors de ces trois sociétés.

alter table public.companies
    add column if not exists societe_de_test boolean not null default false;

alter table public.companies
    add column if not exists societe_de_test_creee_par uuid
        references auth.users (id) on delete set null;

comment on column public.companies.societe_de_test is
    'Société fictive d''essai (expert-comptable, RH) : visible de ses seuls comptes, jamais une vraie société. Posée à la création seulement ; refusée si une DSN a été envoyée.';

comment on column public.companies.societe_de_test_creee_par is
    'Compte qui a créé la société de test en libre-service (limite de cinq par compte, droit de suppression). Vide pour les sociétés de test créées par nos scripts.';

do $$
begin
    if not exists (
        select 1 from pg_constraint
        where conname = 'companies_societe_de_test_createur_check'
          and conrelid = 'public.companies'::regclass
    ) then
        alter table public.companies
            add constraint companies_societe_de_test_createur_check
            check (societe_de_test_creee_par is null or societe_de_test);
    end if;
end $$;

create index if not exists companies_societe_de_test_creee_par_idx
    on public.companies (societe_de_test_creee_par)
    where societe_de_test_creee_par is not null;

-- 2. SIRET unique entre vraies sociétés seulement.
alter table public.companies drop constraint if exists companies_siret_key;
create unique index if not exists companies_siret_vraies_societes_key
    on public.companies (siret)
    where not societe_de_test;

-- 3. La marque : à la création seulement, et jamais après une DSN envoyée.
create or replace function public.garde_societe_de_test()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
    if tg_op = 'UPDATE'
       and new.societe_de_test
       and not coalesce(old.societe_de_test, false)
       and coalesce(current_setting('martine.marquer_societes_de_test', true), '') <> 'on'
    then
        raise exception
            'Société %, la marque « société de test » se pose à la création seulement.', new.id
            using errcode = 'check_violation';
    end if;
    if new.societe_de_test
       and (tg_op = 'INSERT' or not coalesce(old.societe_de_test, false))
       and exists (
           select 1
           from public.dsn_transmissions t
           where t.company_id = new.id
             and (
                 t.status in ('sent', 'acknowledged', 'rejected')
                 or t.submitted_at is not null
             )
       )
    then
        raise exception
            'Une DSN a été envoyée pour la société % : ce n''est pas une société de test.', new.id
            using errcode = 'check_violation';
    end if;
    return new;
end;
$$;

drop trigger if exists companies_garde_societe_de_test on public.companies;
create trigger companies_garde_societe_de_test
    before insert or update of societe_de_test on public.companies
    for each row execute function public.garde_societe_de_test();

-- 4. Garde inverse : jamais une DSN notée envoyée pour une société de test.
create or replace function public.garde_dsn_envoyee_societe_de_test()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
    if (
           new.status in ('sent', 'acknowledged', 'rejected')
           or new.submitted_at is not null
       )
       and exists (
           select 1
           from public.companies c
           where c.id = new.company_id
             and c.societe_de_test
       )
    then
        raise exception
            'Société de test % : aucune DSN n''est déposée sur net-entreprises en son nom.', new.company_id
            using errcode = 'check_violation';
    end if;
    return new;
end;
$$;

drop trigger if exists dsn_transmissions_garde_societe_de_test on public.dsn_transmissions;
create trigger dsn_transmissions_garde_societe_de_test
    before insert or update of status, submitted_at on public.dsn_transmissions
    for each row execute function public.garde_dsn_envoyee_societe_de_test();

-- 5. Suppression d'une société de test vide, en une transaction.
--    Refus (codes lus par backend/app/modules/companies) :
--      MTS01 : pas une société de test (ou introuvable) ;
--      MTS02 : une DSN a été envoyée ;
--      MTS03 : salariés ou bulletins (« Réinitialiser » d'abord).
create or replace function public.supprimer_societe_de_test(p_company_id uuid)
returns text
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_nom text;
    v_table text;
begin
    select c.company_name into v_nom
      from public.companies c
     where c.id = p_company_id and c.societe_de_test
       for update;
    if not found then
        raise exception 'Seule une société de test peut être supprimée ici.'
            using errcode = 'MTS01';
    end if;

    if exists (
        select 1 from public.dsn_transmissions t
         where t.company_id = p_company_id
           and (t.status in ('sent', 'acknowledged', 'rejected') or t.submitted_at is not null)
    ) then
        raise exception 'Une DSN a été envoyée pour cette société : elle ne se supprime pas.'
            using errcode = 'MTS02';
    end if;

    if exists (select 1 from public.employees e where e.company_id = p_company_id)
       or exists (select 1 from public.payslips p where p.company_id = p_company_id)
    then
        raise exception 'Cette société de test a des salariés ou des bulletins. Videz-la d''abord avec « Réinitialiser », puis supprimez-la.'
            using errcode = 'MTS03';
    end if;

    -- Clés sans cascade : les profils qui la désignent la quittent, ses tickets partent.
    update public.profiles set company_id = null where company_id = p_company_id;
    delete from public.support_tickets where company_id = p_company_id;

    -- Tables qui portent company_id sans clé étrangère vers companies (relues en base
    -- le 02/12 ; audit_logs reste : c'est le journal). Enfants avant parents.
    foreach v_table in array array[
        'ijss_reconciliation_notes', 'ijss_received_lines', 'ijss_expected_lines',
        'ijss_import_batches', 'company_ijss_import_profiles',
        'export_dispatches', 'scheduled_exports', 'webhook_configs', 'notifications',
        'onboarding_tasks', 'onboarding_checklists', 'salary_history',
        'employee_time_entries_validations', 'employee_time_day_accounting',
        'employee_time_entries', 'employee_badge_credentials'
    ] loop
        if exists (
            select 1 from information_schema.columns ic
             where ic.table_schema = 'public' and ic.table_name = v_table
               and ic.column_name = 'company_id'
        ) then
            execute format('delete from public.%I where company_id = $1', v_table)
                using p_company_id;
        end if;
    end loop;

    -- Lots de dépôt DSN qui ne visent que cette société (cible, société remplie,
    -- sociétés écrites, photo d'avant le dépôt).
    delete from public.dsn_import_batches b
     where b.id in (
        select r.id
          from (
            select b2.id, x.cid
              from public.dsn_import_batches b2
             cross join lateral (
                select b2.summary ->> 'target_company_id' as cid
                union all select b2.summary -> 'commit_report' ->> 'target_company_id'
                union all select b2.summary -> 'commit_report' -> 'societe_remplie' ->> 'company_id'
                union all select b2.summary -> 'photo_avant_depot' ->> 'company_id'
                union all select v.value
                  from jsonb_each_text(
                      case when jsonb_typeof(b2.summary -> 'commit_report' -> 'companies') = 'object'
                           then b2.summary -> 'commit_report' -> 'companies'
                           else '{}'::jsonb end
                  ) v
             ) x
             where coalesce(x.cid, '') <> ''
          ) r
         group by r.id
        having bool_and(r.cid = p_company_id::text)
     );

    delete from public.companies where id = p_company_id;
    return v_nom;
end;
$$;

revoke all on function public.supprimer_societe_de_test(uuid) from public;
do $$
begin
    if exists (select 1 from pg_roles where rolname = 'anon') then
        revoke all on function public.supprimer_societe_de_test(uuid) from anon;
    end if;
    if exists (select 1 from pg_roles where rolname = 'authenticated') then
        revoke all on function public.supprimer_societe_de_test(uuid) from authenticated;
    end if;
    if exists (select 1 from pg_roles where rolname = 'service_role') then
        grant execute on function public.supprimer_societe_de_test(uuid) to service_role;
    end if;
end $$;

-- 6. Les trois sociétés de test créées à la main (scripts du 24/11, du 27/11 et du 01/12).
--    Le réglage de session ne vit que le temps de ce bloc (une transaction).
do $$
begin
    perform set_config('martine.marquer_societes_de_test', 'on', true);
    update public.companies
       set societe_de_test = true
     where id in (
             'ff624b95-108a-4b2c-98af-9381f772f383',  -- Société test vierge
             '30cbc5a2-76c5-4ebf-ab8c-a6ca244defcb',  -- Société test plasturgie
             '497432a3-b74e-4709-bfb6-bcf41ab0d4bb'   -- Société test métallurgie
           )
       and not societe_de_test;
    perform set_config('martine.marquer_societes_de_test', '', true);
end $$;
