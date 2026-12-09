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

  # Un BEGIN/COMMIT dans le fichier validerait la migration avant son inscription au registre
  # et avant le contrôle des déclencheurs : la transaction unique ne tiendrait plus.
  if grep -qiE '^[[:space:]]*(begin|commit|rollback|start[[:space:]]+transaction)[[:space:]]*;' \
      "$app/supabase/migrations/$migration"; then
    mourir "$migration contient BEGIN/COMMIT : les retirer (la transaction est posée par ce script)"
  fi

  version="${migration%%_*}"; nom="${migration#*_}"; nom="${nom%.sql}"
  deja="$(psql_nouvelle -At -c "select count(*) from supabase_migrations.schema_migrations where version = '$version'")"
  [ "$deja" = "0" ] || mourir "migration $version déjà inscrite au registre : mettre en ligne sans --migration"

  # vm-mettre-a-jour.sh vient d'en faire une : pas deux de suite.
  if [ -z "${MARTINE_SAUVEGARDE_FAITE:-}" ]; then
    "$DOSSIER_SCRIPTS/sauvegarder.sh" --avant-migration || mourir "sauvegarde impossible : migration non appliquée"
  fi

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

# Joués avec leur dossier : controle_declencheurs.sql inclut son voisin par « \ir ».
dire "contrôle du schéma (déclencheurs, essais annulés)"
psql_fichier_du_depot "$app/supabase/controles/controle_declencheurs.sql"
dire "contrôle des colonnes connues des tests"
psql_fichier_du_depot "$app/supabase/controles/controle_colonnes.sql" \
  -v colonnes="$(cat "$app/backend/tests/fixtures/schema_colonnes.json")"
dire "schéma conforme"
