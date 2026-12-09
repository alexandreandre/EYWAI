#!/usr/bin/env bash
# Attend que Martine réponde, par le chemin du relais (l'aiguilleur) : /health de l'API et
# la page d'accueil du site. 3 minutes au plus ; sort en erreur sinon.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/commun.sh"
charger_reglages

port="${AIGUILLEUR_ECOUTE:-8088}"; port="${port##*:}"
for _ in $(seq 1 36); do
  etat="$(docker inspect --format '{{.State.Health.Status}}' martine-api-1 2>/dev/null || echo absent)"
  if [ "$etat" = "healthy" ] \
     && curl -fsS --max-time 5 -H "Host: $DOMAINE_API" "http://127.0.0.1:$port/health" >/dev/null 2>&1 \
     && curl -fsS --max-time 5 -H "Host: $DOMAINE_SITE" "http://127.0.0.1:$port/" -o /dev/null 2>&1; then
    dire "API et site en bonne santé"
    exit 0
  fi
  sleep 5
done
compose_martine logs --tail 40 api site >&2 || true
mourir "l'API ou le site ne répond pas après 3 minutes"
