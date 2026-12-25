#!/usr/bin/env bash
# Attend que Martine réponde par son adresse publique, en HTTPS, comme un poste du client :
# /health de l'API, la page d'accueil du site, et Supabase vu par l'API. 3 minutes au plus.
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
  # La liaison de l'API vers Supabase par l'adresse publique se vérifie depuis son conteneur :
  # c'est là que la chaîne de confiance (confiance.pem) doit tenir.
  if [ "$etat" = "healthy" ] && https /health && https / \
     && docker exec martine-api-1 python -c "import os, httpx; httpx.get('https://$DOMAINE/auth/v1/health', headers={'apikey': os.environ['SUPABASE_KEY']}, timeout=5).raise_for_status()" >/dev/null 2>&1; then
    dire "API et site en bonne santé"
    exit 0
  fi
  sleep 5
done
compose_martine logs --tail 40 api site >&2 || true
mourir "l'API ou le site ne répond pas après 3 minutes"
