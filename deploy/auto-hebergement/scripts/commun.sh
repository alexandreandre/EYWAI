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
  # PGPASSWORD : passé aux conteneurs par « -e PGPASSWORD » (nom seul), jamais en clair dans ps.
  PGPASSWORD="$POSTGRES_PASSWORD"
  export SUPABASE_ANON_KEY SUPABASE_SERVICE_ROLE_KEY POSTGRES_PASSWORD PGPASSWORD
}

# Version en ligne : dernière ligne de config/versions.log (« date heure version commit »).
version_en_ligne() { tail -1 "$MARTINE_RACINE/config/versions.log" 2>/dev/null | cut -d' ' -f3; }

# Certificat de l'adresse publique, et fichier « confiance.pem » donné à l'API : les autorités
# publiques de la machine, plus celles de TLS_CERTIFICAT (l'autorité interne du client y figure
# quand le certificat est signé par elle). Refait à chaque fois : suit le renouvellement.
preparer_tls() {
  : "${TLS_CERTIFICAT:=$MARTINE_RACINE/config/tls/certificat.pem}" "${TLS_CLE:=$MARTINE_RACINE/config/tls/cle.pem}"
  [ -s "$TLS_CERTIFICAT" ] || mourir "certificat absent : $TLS_CERTIFICAT (voir README, « HTTPS »)"
  [ -s "$TLS_CLE" ] || mourir "clé du certificat absente : $TLS_CLE"
  [ "$(openssl x509 -in "$TLS_CERTIFICAT" -noout -pubkey | sha256sum)" = "$(openssl pkey -in "$TLS_CLE" -pubout | sha256sum)" ] \
    || mourir "le certificat et sa clé ne vont pas ensemble ($TLS_CERTIFICAT, $TLS_CLE)"
  grep -q 'does match' <<<"$(openssl x509 -in "$TLS_CERTIFICAT" -noout -checkhost "$DOMAINE")" \
    || mourir "le certificat ne couvre pas $DOMAINE"
  # L'alerte d'expiration part du contrôle quotidien (controler-sauvegardes.sh) ; ici, un mot.
  openssl x509 -in "$TLS_CERTIFICAT" -noout -checkend $((30 * 86400)) >/dev/null \
    || dire "ATTENTION : le certificat HTTPS expire dans moins de 30 jours"
  # Fichier temporaire propre à chaque lancement (plusieurs peuvent tourner en même temps), et
  # remplacement seulement si le contenu change : un conteneur en marche garde son fichier monté.
  local confiance="$MARTINE_RACINE/config/tls/confiance.pem" tmp
  tmp="$(mktemp "$confiance.XXXXXX")"
  cat /etc/ssl/certs/ca-certificates.crt "$TLS_CERTIFICAT" > "$tmp"
  chmod 644 "$tmp"
  # -T : si Docker a créé confiance.pem en dossier (fichier absent à un démarrage), échec net.
  if cmp -s "$tmp" "$confiance"; then rm -f "$tmp"; else mv -fT "$tmp" "$confiance"; fi
  export TLS_CERTIFICAT TLS_CLE
}

# docker compose de Martine (API, site, aiguilleur).
# Sans MARTINE_VERSION, ce sont les images de la version en ligne qui servent.
compose_martine() {
  MARTINE_VERSION="${MARTINE_VERSION:-$(version_en_ligne)}"
  export MARTINE_VERSION="${MARTINE_VERSION:-local}"
  exporter_cles_supabase
  preparer_tls
  export MARTINE_RACINE DOMAINE MARTINE_SITE_ENV
  docker compose --project-directory "$DOSSIER_DEPLOIEMENT" -f "$DOSSIER_DEPLOIEMENT/compose.martine.yml" "$@"
}

compose_supabase() { (cd "$SUPABASE_DIR" && docker compose "$@"); }

# Démarre Supabase et attend que TOUS ses services soient prêts : auth et storage
# créent leurs tables au démarrage, une restauration ne doit pas passer avant eux.
demarrer_supabase() { compose_supabase up -d --wait --wait-timeout 600; }

# psql dans le conteneur de la base, en postgres (lecture de fichiers via stdin).
psql_nouvelle() {
  docker exec -i -e PGPASSWORD supabase-db \
    psql -h 127.0.0.1 -U postgres -d postgres -v ON_ERROR_STOP=1 -X -q "$@"
}

# Joue un fichier SQL du dépôt dans la base de la VM, avec son dossier : les « \ir »
# (inclusion relative) du fichier trouvent ainsi leurs voisins.
psql_fichier_du_depot() {
  local fichier="$1"; shift
  local dossier; dossier="$(dirname "$fichier")"
  docker exec supabase-db rm -rf /tmp/sql-depot
  docker cp "$dossier/." supabase-db:/tmp/sql-depot/
  docker exec -i -e PGPASSWORD supabase-db \
    psql -h 127.0.0.1 -U postgres -d postgres -v ON_ERROR_STOP=1 -X -q "$@" -f "/tmp/sql-depot/$(basename "$fichier")"
  docker exec supabase-db rm -rf /tmp/sql-depot
}

# psql vers l'ancienne base (Supabase cloud), depuis l'image Postgres de Supabase.
psql_ancienne() {
  [ -n "${ANCIENNE_BASE_URL:-}" ] || mourir "ANCIENNE_BASE_URL vide dans $REGLAGES"
  docker run --rm -i --network host -e ANCIENNE_BASE_URL --entrypoint sh "$(image_postgres)" \
    -c 'exec psql "$ANCIENNE_BASE_URL" -v ON_ERROR_STOP=1 -X -q "$@"' psql "$@"
}

image_postgres() { docker inspect --format '{{.Config.Image}}' supabase-db; }

alerter() {
  local sujet="$1" corps="${2:-}"
  "$DOSSIER_SCRIPTS/alerte.sh" "$sujet" "$corps" || dire "alerte non envoyée : $sujet"
}

# « supabase db dump » choisit l'image de pg_dump d'après le config.toml du dossier courant :
# celui du dépôt dit Postgres 15, la base est en 17. On lui donne donc un dossier à lui.
supabase_dump() {
  local url="$1"; shift
  local cli="$MARTINE_RACINE/config/cli"
  if [ ! -f "$cli/supabase/config.toml" ]; then
    mkdir -p "$cli/supabase"
    printf 'project_id = "martine-vm"\n\n[db]\nmajor_version = 17\n' > "$cli/supabase/config.toml"
  fi
  local option=(--db-url "$url")
  grep -q -- '--db-url' <<<"$(supabase db dump --help 2>&1)" || option=(--remote="$url")
  (cd "$cli" && supabase --workdir "$cli" db dump "${option[@]}" "$@")
}

# Restaure un jeu de dumps (roles.sql, schema.sql, data.sql, historique) dans la base de la VM,
# en UNE transaction : soit tout passe (registre des migrations compris), soit rien.
# Procédure officielle Supabase « Backup and Restore using the CLI ».
restaurer_dumps() {
  local dossier="$1"
  for f in roles.sql schema.sql data.sql historique_schema.sql historique_data.sql; do
    [ -s "$dossier/$f" ] || mourir "dump absent ou vide : $dossier/$f"
  done
  # Erreur connue de la doc Supabase : ce GRANT échoue hors plateforme.
  sed -i -E 's/^(GRANT "postgres" TO "cli_login_postgres".*)$/-- \1/' "$dossier/roles.sql"
  docker exec supabase-db rm -rf /tmp/restauration
  docker cp "$dossier/." supabase-db:/tmp/restauration/
  docker exec -e PGPASSWORD supabase-db psql -h 127.0.0.1 -U postgres -d postgres -X \
    --single-transaction --variable ON_ERROR_STOP=1 \
    --file /tmp/restauration/roles.sql \
    --file /tmp/restauration/schema.sql \
    --file /tmp/restauration/historique_schema.sql \
    --command 'SET session_replication_role = replica' \
    --file /tmp/restauration/data.sql \
    --file /tmp/restauration/historique_data.sql
  docker exec supabase-db rm -rf /tmp/restauration
}

base_vide() {
  local n
  n="$(psql_nouvelle -At -c "select count(*) from information_schema.tables where table_schema = 'public'")"
  [ "$n" = "0" ]
}

# Verrou des données : sauvegarde, copie et restauration ne se croisent jamais.
prendre_verrou_donnees() {
  exec 8>"$MARTINE_RACINE/sauvegardes/.verrou-donnees"
  flock -w 3600 8 || mourir "une sauvegarde, une copie ou une restauration tourne depuis plus d'une heure"
}
