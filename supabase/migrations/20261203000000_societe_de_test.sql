-- Sociétés de test : des sociétés fictives où un expert-comptable ou la RH essaie Martine
-- (dépôt de DSN, paies d'essai) sans rien mêler aux vraies sociétés. Jusqu'ici, rien ne
-- les distinguait d'une vraie société.
--
-- 1. La marque `societe_de_test`, et le compte qui a créé la société en libre-service
--    (`societe_de_test_creee_par`). Ce compte porte la limite de cinq sociétés de test par
--    compte et le droit de suppression. Il est vide pour les sociétés créées par nos
--    scripts.
-- 2. Une garde : une société dont une DSN a réellement été envoyée est une vraie société,
--    et la base refuse d'y poser la marque. « Envoyée » : statut sent, acknowledged
--    (accusé de réception ou dépôt manuel confirmé) ou rejected (envoyée puis rejetée),
--    ou une date d'envoi renseignée (backend/app/modules/net_entreprises).
-- 3. La garde inverse : aucune DSN d'une société de test n'est notée envoyée
--    (dsn_transmissions au statut sent, acknowledged ou rejected, ou datée d'envoi). Le
--    serveur refuse déjà ces gestes (backend/app/modules/net_entreprises) ; la base tient
--    les deux sens.
-- 4. La marque posée sur les trois sociétés de test créées à la main sur la base de test,
--    par leur identifiant. Sur une base où elles n'existent pas, la mise à jour ne touche
--    rien.
--
-- Idempotente : se rejoue sans effet. Ne modifie aucune donnée hors de ces trois sociétés ;
-- seuls companies (colonnes, déclencheur) et dsn_transmissions (déclencheur) sont touchées.

alter table public.companies
    add column if not exists societe_de_test boolean not null default false;

alter table public.companies
    add column if not exists societe_de_test_creee_par uuid
        references auth.users (id) on delete set null;

comment on column public.companies.societe_de_test is
    'Société fictive d''essai (expert-comptable, RH) : visible de ses seuls comptes, jamais une vraie société. Refusée par la base si une DSN a été envoyée.';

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

-- Garde : jamais la marque sur une société dont une DSN a réellement été envoyée.
create or replace function public.garde_societe_de_test()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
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

-- Garde inverse : jamais une DSN notée envoyée pour une société de test.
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

-- Les trois sociétés de test créées à la main (scripts du 24/11, du 27/11 et du 01/12).
update public.companies
   set societe_de_test = true
 where id in (
         'ff624b95-108a-4b2c-98af-9381f772f383',  -- Société test vierge
         '30cbc5a2-76c5-4ebf-ab8c-a6ca244defcb',  -- Société test plasturgie
         '497432a3-b74e-4709-bfb6-bcf41ab0d4bb'   -- Société test métallurgie
       )
   and not societe_de_test;
