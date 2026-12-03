#!/usr/bin/env bash
# Essai des contrôles du schéma (controle_declencheurs.sql, controle_colonnes.sql) sur une base
# jetable : il doit refuser chaque défaut connu, laisser passer un schéma sain
# et n'écrire rien.
#
# Usage : supabase/controles/essai_controle_declencheurs.sh postgresql://postgres@localhost:5432/postgres
# Refuse toute base qui n'est pas locale : l'essai vide le schéma public.
set -euo pipefail

URL="${1:?donner l URL de la base Postgres jetable}"
case "$URL" in
  *@localhost:*|*@localhost/*|*@127.0.0.1:*|*@127.0.0.1/*) ;;
  *) echo "Refusé : base non locale ($URL). L'essai vide le schéma public." >&2; exit 2 ;;
esac

ICI="$(cd "$(dirname "$0")" && pwd)"
CONTROLE="$ICI/controle_declencheurs.sql"
p() { psql "$URL" -X -q -v ON_ERROR_STOP=1 "$@"; }
echecs=0

attendu_refus() { # $1 = intitulé, $2 = texte attendu dans le refus
  local sortie
  if sortie=$(psql "$URL" -X -q -f "$CONTROLE" 2>&1); then
    echo "ÉCHEC — $1 : le contrôle est passé alors qu'il devait refuser."; echecs=$((echecs + 1))
  elif ! grep -q "$2" <<<"$sortie"; then
    echo "ÉCHEC — $1 : refus sans « $2 »."; echo "$sortie"; echecs=$((echecs + 1))
  else
    echo "ok — $1 : refusé ($2)."
  fi
}

attendu_passage() { # $1 = intitulé, $2 = texte attendu dans la sortie (facultatif)
  local sortie
  if ! sortie=$(psql "$URL" -X -q -f "$CONTROLE" 2>&1); then
    echo "ÉCHEC — $1 : le contrôle a refusé un schéma sain."; echo "$sortie"; echecs=$((echecs + 1))
  elif [ -n "${2:-}" ] && ! grep -q "$2" <<<"$sortie"; then
    echo "ÉCHEC — $1 : sortie sans « $2 »."; echo "$sortie"; echecs=$((echecs + 1))
  else
    echo "ok — $1 : passé."
  fi
}

p -c "drop schema if exists public cascade; create schema public;"
p <<'SQL'
create function public.update_updated_at_column() returns trigger language plpgsql as $$
begin new.updated_at = now(); return new; end $$;

-- Le cas du 03/12 : le déclencheur écrit une colonne que la table n'a pas.
create table public.salary_advance_payments(
  id serial primary key, payment_amount numeric not null, created_at timestamptz default now());
create trigger update_salary_advance_payments_updated_at before update on public.salary_advance_payments
  for each row execute function public.update_updated_at_column();
insert into public.salary_advance_payments(payment_amount) values (1027.44);

-- Une table saine, avec sa colonne.
create table public.salary_advances(
  id serial primary key, approved_amount numeric, updated_at timestamptz default '2026-01-01');
create trigger update_salary_advances_updated_at before update on public.salary_advances
  for each row execute function public.update_updated_at_column();
insert into public.salary_advances(approved_amount) values (1027.44);
SQL
attendu_refus "colonne absente lue dans la fonction" "salary_advance_payments : le déclencheur update_salary_advance_payments_updated_at"

# Le déclencheur d'une table vide est trouvé aussi (lecture seule).
p -c "delete from public.salary_advance_payments;"
attendu_refus "colonne absente, table vide" "salary_advance_payments : le déclencheur"

# La correction de la migration du 03/12 : le contrôle passe.
p -c "alter table public.salary_advance_payments add column if not exists updated_at timestamptz not null default now();"
p -c "insert into public.salary_advance_payments(payment_amount) values (1027.44);"
attendu_passage "schéma corrigé" "aucun défaut de déclencheur"

# Un défaut que seule l'exécution montre : la fonction écrit une colonne d'une autre table.
p <<'SQL'
create table public.journal(id serial primary key, quand timestamptz);
create function public.journaliser() returns trigger language plpgsql as $$
begin update public.journal set colonne_disparue = now(); return new; end $$;
create trigger journaliser_avance after update on public.salary_advances
  for each row execute function public.journaliser();
SQL
attendu_refus "colonne absente d'une autre table, vue à l'exécution" "salary_advances : modifier une ligne échoue (42703)"
p -c "drop trigger journaliser_avance on public.salary_advances;"

# Une garde métier qui refuse la modification : un avis, pas un défaut.
p <<'SQL'
create table public.bulletins(id serial primary key, valide boolean default true, updated_at timestamptz);
create function public.garde_bulletin_valide() returns trigger language plpgsql as $$
begin if old.valide then raise exception 'Bulletin validé : modification refusée.'; end if; return new; end $$;
create trigger garde_bulletin before update on public.bulletins
  for each row execute function public.garde_bulletin_valide();
insert into public.bulletins default values;
SQL
attendu_passage "garde métier : avis seulement" "Avis : bulletins : modification refusée par une garde"

# Une ligne verrouillée par un utilisateur : sautée après 2 s, dite, pas bloquante.
psql "$URL" -X -q -c "begin; select * from public.salary_advances for update; select pg_sleep(8); commit;" >/dev/null 2>&1 &
verrou=$!
sleep 1
attendu_passage "ligne verrouillée" "ligne verrouillée par un utilisateur"
wait "$verrou" || true

# Rien n'a été écrit : les dates posées par les déclencheurs n'ont pas bougé.
DATES="set timezone = 'UTC'; select string_agg(updated_at::text, ',' order by id) from public.salary_advances"
avant=$(p -At -c "$DATES")
attendu_passage "nouveau passage"
apres=$(p -At -c "$DATES")
if [ -n "$avant" ] && [ "$avant" = "$apres" ] && [ "${avant:0:10}" = "2026-01-01" ]; then
  echo "ok — rien n'est écrit : updated_at inchangé ($apres)."
else
  echo "ÉCHEC — le contrôle a écrit : avant $avant, après $apres."; echecs=$((echecs + 1))
fi

# Contrôle des colonnes (controle_colonnes.sql) : le fichier des tests unitaires
# ne doit annoncer aucune colonne absente de la base.
COLONNES="$ICI/controle_colonnes.sql"
p -c "drop schema public cascade; create schema public; create table public.salary_advance_payments(id int, payment_amount numeric, updated_at timestamptz);"
if sortie=$(psql "$URL" -X -q --set ON_ERROR_STOP=1 -v colonnes='{"salary_advance_payments":["id","payment_amount","updated_at"]}' -f "$COLONNES" 2>&1) \
   && grep -q "les 3 colonnes annoncées" <<<"$sortie"; then
  echo "ok — colonnes conformes : passé."
else
  echo "ÉCHEC — colonnes conformes refusées."; echo "$sortie"; echecs=$((echecs + 1))
fi
if sortie=$(psql "$URL" -X -q --set ON_ERROR_STOP=1 -v colonnes='{"salary_advance_payments":["id","colonne_sans_migration"]}' -f "$COLONNES" 2>&1); then
  echo "ÉCHEC — colonne annoncée sans migration : passée."; echecs=$((echecs + 1))
elif grep -q "salary_advance_payments.colonne_sans_migration" <<<"$sortie"; then
  echo "ok — colonne annoncée sans migration : refusée."
else
  echo "ÉCHEC — refus sans le nom de la colonne."; echo "$sortie"; echecs=$((echecs + 1))
fi

p -c "drop schema public cascade; create schema public;"
if [ "$echecs" -gt 0 ]; then echo "$echecs échec(s)."; exit 1; fi
echo "Contrôles du schéma : tous les essais passent."
