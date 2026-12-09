#!/usr/bin/env bash
# Fonctions partagées par les scripts de la VM. À charger avec « . commun.sh ».
set -euo pipefail

DOSSIER_SCRIPTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DOSSIER_DEPLOIEMENT="$(dirname "$DOSSIER_SCRIPTS")"
MARTINE_RACINE="${MARTINE_RACINE:-/srv/martine}"
REGLAGES="$MARTINE_RACINE/config/reglages.env"

dire() { printf '%s  %s\n' "$(date '+%F %T')" "$*"; }
mourir() { dire "ERREUR : $*" >&2; exit 1; }

charger_reglages() {
  [ -f "$REGLAGES" ] || mourir "réglages absents : $REGLAGES (modèle : $DOSSIER_DEPLOIEMENT/reglages.env.exemple)"
  set -a
  # shellcheck disable=SC1090
  . "$REGLAGES"
  set +a
  SUPABASE_DIR="$MARTINE_RACINE/supabase"
}

# Lit une valeur du .env de Supabase sans exécuter le fichier.
valeur_supabase() {
  local nom="$1" fichier="$SUPABASE_DIR/.env"
  [ -f "$fichier" ] || mourir "$fichier absent : lancer installer.sh"
  { grep -E "^${nom}=" "$fichier" || true; } | tail -1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//'
}

exporter_cles_supabase() {
  SUPABASE_ANON_KEY="$(valeur_supabase ANON_KEY)"
  SUPABASE_SERVICE_ROLE_KEY="$(valeur_supabase SERVICE_ROLE_KEY)"
  POSTGRES_PASSWORD="$(valeur_supabase POSTGRES_PASSWORD)"
  [ -n "$SUPABASE_ANON_KEY" ] && [ -n "$SUPABASE_SERVICE_ROLE_KEY" ] && [ -n "$POSTGRES_PASSWORD" ] \
    || mourir "clés Supabase introuvables dans $SUPABASE_DIR/.env"
  export SUPABASE_ANON_KEY SUPABASE_SERVICE_ROLE_KEY POSTGRES_PASSWORD
}

# Version en ligne : dernière ligne de config/versions.log (« date heure version commit »).
version_en_ligne() { tail -1 "$MARTINE_RACINE/config/versions.log" 2>/dev/null | cut -d' ' -f3; }

# docker compose de Martine (API, site, aiguilleur), avec le relais si RELAIS_IP est donné.
# Sans MARTINE_VERSION, ce sont les images de la version en ligne qui servent.
compose_martine() {
  MARTINE_VERSION="${MARTINE_VERSION:-$(version_en_ligne)}"
  export MARTINE_VERSION="${MARTINE_VERSION:-local}"
  local fichiers=(-f "$DOSSIER_DEPLOIEMENT/compose.martine.yml")
  if [ -n "${RELAIS_IP:-}" ]; then
    local relais="$MARTINE_RACINE/config/compose.relais.yml"
    cat > "$relais" <<EOF
services:
  api:
    extra_hosts:
      - "${DOMAINE_FICHIERS}:${RELAIS_IP}"
EOF
    fichiers+=(-f "$relais")
  fi
  exporter_cles_supabase
  export MARTINE_RACINE DOMAINE_SITE DOMAINE_API DOMAINE_FICHIERS AIGUILLEUR_ECOUTE MARTINE_SITE_ENV
  docker compose --project-directory "$DOSSIER_DEPLOIEMENT" "${fichiers[@]}" "$@"
}

compose_supabase() { (cd "$SUPABASE_DIR" && docker compose "$@"); }

# psql dans le conteneur de la base, en postgres (lecture de fichiers via stdin).
psql_nouvelle() {
  docker exec -i -e PGPASSWORD="$POSTGRES_PASSWORD" supabase-db \
    psql -h 127.0.0.1 -U postgres -d postgres -v ON_ERROR_STOP=1 -X -q "$@"
}

# psql vers l'ancienne base (Supabase cloud), depuis l'image Postgres de Supabase.
psql_ancienne() {
  [ -n "${ANCIENNE_BASE_URL:-}" ] || mourir "ANCIENNE_BASE_URL vide dans $REGLAGES"
  docker run --rm -i --network host --entrypoint psql "$(image_postgres)" \
    "$ANCIENNE_BASE_URL" -v ON_ERROR_STOP=1 -X -q "$@"
}

image_postgres() { docker inspect --format '{{.Config.Image}}' supabase-db; }

alerter() {
  local sujet="$1" corps="${2:-}"
  "$DOSSIER_SCRIPTS/alerte.sh" "$sujet" "$corps" || dire "alerte non envoyée : $sujet"
}

# Lance la commande de la CLI Supabase « db dump » avec le bon nom d'option selon sa version.
supabase_dump() {
  local url="$1"; shift
  if grep -q -- '--db-url' <<<"$(supabase db dump --help 2>&1)"; then
    supabase db dump --db-url "$url" "$@"
  else
    supabase db dump --remote="$url" "$@"
  fi
}

# Restaure un jeu de dumps (roles.sql, schema.sql, data.sql, historique) dans la base de la VM.
# Procédure officielle Supabase « Backup and Restore using the CLI ».
restaurer_dumps() {
  local dossier="$1"
  for f in roles.sql schema.sql data.sql historique_schema.sql historique_data.sql; do
    [ -s "$dossier/$f" ] || mourir "dump absent ou vide : $dossier/$f"
  done
  # Erreur connue de la doc Supabase : ce GRANT échoue hors plateforme.
  sed -i -E 's/^(GRANT "postgres" TO "cli_login_postgres".*)$/-- \1/' "$dossier/roles.sql"
  docker cp "$dossier/." supabase-db:/tmp/restauration/
  docker exec -e PGPASSWORD="$POSTGRES_PASSWORD" supabase-db psql -h 127.0.0.1 -U postgres -d postgres -X \
    --single-transaction --variable ON_ERROR_STOP=1 \
    --file /tmp/restauration/roles.sql \
    --file /tmp/restauration/schema.sql \
    --command 'SET session_replication_role = replica' \
    --file /tmp/restauration/data.sql
  docker exec -e PGPASSWORD="$POSTGRES_PASSWORD" supabase-db psql -h 127.0.0.1 -U postgres -d postgres -X \
    --single-transaction --variable ON_ERROR_STOP=1 \
    --file /tmp/restauration/historique_schema.sql \
    --file /tmp/restauration/historique_data.sql
  docker exec supabase-db rm -rf /tmp/restauration
}

base_vide() {
  local n
  n="$(psql_nouvelle -At -c "select count(*) from information_schema.tables where table_schema = 'public'")"
  [ "$n" = "0" ]
}
