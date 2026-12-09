#!/usr/bin/env bash
# Compte les lignes de chaque table des deux côtés (ancien Supabase, VM) et liste les écarts.
# Lecture seule des deux côtés. Pendant une répétition, l'ancien site vit encore :
# de petits écarts sur les tables vivantes sont attendus. Le jour de la bascule : zéro.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/commun.sh"
charger_reglages
exporter_cles_supabase

requete="$(cat <<'SQL'
select format('select %L, count(*) from %I.%I', n.nspname || '.' || c.relname, n.nspname, c.relname)
from pg_class c join pg_namespace n on n.oid = c.relnamespace
where c.relkind in ('r', 'p')
  and (n.nspname = 'public'
       or (n.nspname, c.relname) in (('auth', 'users'), ('auth', 'identities'),
                                     ('storage', 'buckets'), ('storage', 'objects'),
                                     ('supabase_migrations', 'schema_migrations')))
order by 1
\gexec
SQL
)"

dossier="$(mktemp -d)"
trap 'rm -rf "$dossier"' EXIT
psql_ancienne -At -F $'\t' <<<"$requete" | LC_ALL=C sort > "$dossier/ancienne"
psql_nouvelle -At -F $'\t' <<<"$requete" | LC_ALL=C sort > "$dossier/nouvelle"

ecarts="$(LC_ALL=C join -t $'\t' -a 1 -a 2 -e ABSENTE -o 0,1.2,2.2 "$dossier/ancienne" "$dossier/nouvelle" \
  | awk -F'\t' '$2 != $3 { printf "  %-55s ancienne %-10s VM %s\n", $1, $2, $3 }')"

echo "Tables comparées : $(wc -l < "$dossier/ancienne") (ancienne), $(wc -l < "$dossier/nouvelle") (VM)"
echo "Lignes : $(awk -F'\t' '{s+=$2} END {print s}' "$dossier/ancienne") (ancienne), $(awk -F'\t' '{s+=$2} END {print s}' "$dossier/nouvelle") (VM)"
if [ -z "$ecarts" ]; then
  echo "Aucun écart."
else
  echo "Écarts :"
  echo "$ecarts"
  exit 1
fi
