#!/usr/bin/env bash
# Applique UNE migration nommée, comme deploy-test-env.yml : même nom imposé, même transaction
# avec l'inscription au registre et le contrôle des déclencheurs, puis contrôles du schéma.
# Usage : appliquer-migration.sh AAAAMMJJHHMMSS_nom.sql   (fichier de supabase/migrations dans app/)
# Sans nom : seulement les contrôles du schéma (lecture seule, essais annulés).
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/commun.sh"
charger_reglages
exporter_cles_supabase
app="$MARTINE_RACINE/app"
migration="${1:-}"

if [ -n "$migration" ]; then
  case "$migration" in */*) mourir "donner le nom du fichier seul, sans chemin";; esac
  grep -Eq '^[0-9]{14}_[a-z0-9_]+\.sql$' <<<"$migration" \
    || mourir "nom attendu : AAAAMMJJHHMMSS_nom_en_minuscules.sql"
  [ -f "$app/supabase/migrations/$migration" ] || mourir "supabase/migrations/$migration introuvable dans $app"

  version="${migration%%_*}"; nom="${migration#*_}"; nom="${nom%.sql}"
  deja="$(psql_nouvelle -At -c "select count(*) from supabase_migrations.schema_migrations where version = '$version'")"
  [ "$deja" = "0" ] || mourir "migration $version déjà inscrite au registre : mettre en ligne sans --migration"

  "$DOSSIER_SCRIPTS/sauvegarder.sh" --avant-migration || mourir "sauvegarde impossible : migration non appliquée"

  dire "migration $migration"
  # Les trois fichiers à la suite, dans une seule transaction (--single-transaction -f -) :
  # soit tout passe, soit rien, comme dans le workflow.
  {
    cat "$app/supabase/migrations/$migration"
    echo
    printf "insert into supabase_migrations.schema_migrations (version, name, created_by) values ('%s', '%s', 'vm-martine') on conflict (version) do nothing;\n" "$version" "$nom"
    cat "$app/supabase/controles/controle_declencheurs_bloc.sql"
  } | psql_nouvelle --single-transaction -f -
  dire "migration appliquée et inscrite au registre ($version, $nom)"
fi

dire "contrôle du schéma (déclencheurs, essais annulés)"
psql_nouvelle < "$app/supabase/controles/controle_declencheurs.sql"
dire "contrôle des colonnes connues des tests"
psql_nouvelle -v colonnes="$(cat "$app/backend/tests/fixtures/schema_colonnes.json")" \
  < "$app/supabase/controles/controle_colonnes.sql"
dire "schéma conforme"
