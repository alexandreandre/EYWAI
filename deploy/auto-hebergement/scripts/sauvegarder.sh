#!/usr/bin/env bash
# Sauvegarde chiffrée (restic) : base, fichiers et réglages, sur la machine et hors de la machine.
#
# Usage : sauvegarder.sh                    sauvegarde de la nuit (étiquette « nuit », tri des anciennes)
#         sauvegarder.sh --avant-<motif>    avant une mise en ligne, une migration, un écrasement…
#
# Base : deux formes, pour deux usages.
#   - format CLI Supabase (rôles, schéma, données, historique) : se restaure dans un Supabase
#     neuf, comme la copie initiale (restaurer.sh) ;
#   - pg_dump brut (-Fc) : pour aller rechercher une table ou une ligne (pg_restore).
# Conservation : 30 jours, puis une par mois pendant 5 ans ; les « avant-… » 90 jours.
# Les « avant-… » ne bloquent pas sur le dépôt distant (alerte seulement) : une mise en ligne
# ou une restauration ne doit pas dépendre de Google Cloud.
# Garde-fou : une base dont les données fondent de moitié depuis la dernière sauvegarde n'est
# pas sauvegardée (alerte) ; MARTINE_ACCEPTER_BAISSE=1 pour passer outre, après vérification.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/commun.sh"
charger_reglages
exporter_cles_supabase

motif="${1:---nuit}"
case "$motif" in --nuit|--avant-*) ;; *) mourir "option inconnue : $motif";; esac
etiquette="${motif#--}"; famille="${etiquette%%-*}"   # nuit | avant

dumps="$MARTINE_RACINE/sauvegardes/dumps"

# Toute sortie en erreur, quelle qu'en soit la cause, envoie une alerte ; les dumps en clair
# ne restent jamais sur le disque.
fin() {
  local code=$?
  rm -f "${dumps:?}"/* 2>/dev/null || true
  [ "$code" -eq 0 ] || alerter "SAUVEGARDE EN ÉCHEC ($etiquette)" "La sauvegarde « $etiquette » a échoué (code $code).
Journal : $MARTINE_RACINE/journaux/sauvegarde-$(date +%F).log"
}
trap fin EXIT

# Appelée par copier-donnees.sh ou restaurer.sh, qui tiennent déjà le verrou.
[ -n "${MARTINE_VERROU_TENU:-}" ] || prendre_verrou_donnees

export RESTIC_PASSWORD_FILE="$MARTINE_RACINE/config/restic.motdepasse"
[ -s "$RESTIC_PASSWORD_FILE" ] || mourir "mot de passe restic absent ($RESTIC_PASSWORD_FILE)"

mkdir -p "$dumps"; chmod 700 "$dumps"
rm -f "${dumps:?}"/*

# 1. Base au format CLI, par le pooler local (utilisateur postgres.<tenant>)
dire "1/4 base (format CLI Supabase)"
tenant="$(valeur_supabase POOLER_TENANT_ID)"
port="$(valeur_supabase POSTGRES_PORT)"
mdp="$(jq -rn --arg p "$POSTGRES_PASSWORD" '$p|@uri')"
url="postgresql://postgres.${tenant}:${mdp}@127.0.0.1:${port:-5432}/postgres"
supabase_dump "$url" -f "$dumps/roles.sql" --role-only
supabase_dump "$url" -f "$dumps/schema.sql"
# Tables de Storage récentes, absentes du Supabase auto-hébergé (doc Supabase) :
supabase_dump "$url" -f "$dumps/data.sql" --use-copy --data-only \
    -x storage.buckets_vectors -x storage.vector_indexes
supabase_dump "$url" -f "$dumps/historique_schema.sql" --schema supabase_migrations
supabase_dump "$url" -f "$dumps/historique_data.sql" --use-copy --data-only --schema supabase_migrations

# 2. Base brute, depuis le conteneur (même version de pg_dump que le serveur)
dire "2/4 base (pg_dump brut)"
docker exec -e PGPASSWORD supabase-db \
  pg_dump -h 127.0.0.1 -U supabase_admin -d postgres -Fc > "$dumps/base.dump"
[ -s "$dumps/base.dump" ] || mourir "dump brut vide"
chmod 600 "$dumps"/*

# Garde-fou : données fondues de moitié depuis la dernière sauvegarde réussie
taille="$(stat -c %s "$dumps/data.sql")"
repere="$MARTINE_RACINE/sauvegardes/taille-donnees"
if [ -f "$repere" ] && [ "$taille" -lt $(( $(cat "$repere") / 2 )) ] && [ -z "${MARTINE_ACCEPTER_BAISSE:-}" ]; then
  mourir "données anormalement petites ($taille octets contre $(cat "$repere") la dernière fois) : base vidée ? Sauvegarde refusée"
fi

a_sauver=(
  "$dumps"
  "$SUPABASE_DIR/volumes/storage"
  "$SUPABASE_DIR/.env"
  "$SUPABASE_DIR/docker-compose.martine.yml"
  "$MARTINE_RACINE/config"
)
sauver() {  # sauver DEPOT — « || return 1 » partout : appelée aussi dans un « if », où set -e ne joue pas
  local depot="$1"
  restic -r "$depot" cat config >/dev/null 2>&1 || restic -r "$depot" init || return 1
  restic -r "$depot" backup --quiet --tag "$famille" --tag "$etiquette" \
    --exclude "$RESTIC_PASSWORD_FILE" --exclude "$MARTINE_RACINE/config/tls" "${a_sauver[@]}" || return 1
  if [ "$famille" = "nuit" ]; then
    restic -r "$depot" forget --quiet --tag nuit --keep-daily 30 --keep-monthly 60 --prune || return 1
    restic -r "$depot" forget --quiet --tag avant --keep-within 90d --prune || return 1
  fi
}

dire "3/4 dépôt local ($RESTIC_DEPOT_LOCAL)"
sauver "$RESTIC_DEPOT_LOCAL"

if [ -n "${RESTIC_DEPOT_DISTANT:-}" ]; then
  dire "4/4 dépôt distant ($RESTIC_DEPOT_DISTANT)"
  if [ "$famille" = "nuit" ]; then
    sauver "$RESTIC_DEPOT_DISTANT"
  elif ! sauver "$RESTIC_DEPOT_DISTANT"; then
    alerter "SAUVEGARDE DISTANTE EN ÉCHEC ($etiquette)" "La copie locale est faite ; la copie distante a échoué. Elle repartira avec la sauvegarde de la nuit."
  fi
else
  dire "4/4 pas de dépôt distant réglé (RESTIC_DEPOT_DISTANT vide)"
fi

echo "$taille" > "$repere"
date '+%F %T' > "$MARTINE_RACINE/sauvegardes/derniere-reussie-$famille"
dire "sauvegarde « $etiquette » réussie"
