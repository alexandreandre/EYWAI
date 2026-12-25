#!/usr/bin/env bash
# Attend que Martine réponde par son adresse publique, en HTTPS, comme un poste du client :
# /health de l'API, la page d'accueil du site, et l'API de Supabase. 3 minutes au plus.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/commun.sh"
charger_reglages

preparer_tls
https() {  # https CHEMIN : le nom résolu vers la machine, le certificat vérifié
  curl -fsS --max-time 5 --resolve "$DOMAINE:443:127.0.0.1" --cacert "$MARTINE_RACINE/config/tls/confiance.pem" \
    "https://$DOMAINE$1" -o /dev/null "${@:2}" 2>/dev/null
}
for _ in $(seq 1 36); do
  etat="$(docker inspect --format '{{.State.Health.Status}}' martine-api-1 2>/dev/null || echo absent)"
  if [ "$etat" = "healthy" ] && https /health && https / \
     && https /auth/v1/health -H "apikey: $(valeur_supabase ANON_KEY)"; then
    dire "API et site en bonne santé"
    exit 0
  fi
  sleep 5
done
compose_martine logs --tail 40 api site >&2 || true
mourir "l'API ou le site ne répond pas après 3 minutes"
