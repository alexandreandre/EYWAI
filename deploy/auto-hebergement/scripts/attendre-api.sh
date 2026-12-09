#!/usr/bin/env bash
# Attend que l'API réponde sur /health (3 minutes au plus). Sort en erreur sinon.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/commun.sh"
charger_reglages

port="${AIGUILLEUR_ECOUTE:-8088}"; port="${port##*:}"
for _ in $(seq 1 36); do
  etat="$(docker inspect --format '{{.State.Health.Status}}' martine-api-1 2>/dev/null || echo absent)"
  if [ "$etat" = "healthy" ]; then
    # Et par le chemin du relais : l'aiguilleur doit servir l'API sous son nom.
    if curl -fsS --max-time 5 -H "Host: $DOMAINE_API" "http://127.0.0.1:$port/health" >/dev/null; then
      dire "API en bonne santé"
      exit 0
    fi
  fi
  sleep 5
done
compose_martine logs --tail 80 api >&2 || true
mourir "l'API ne répond pas sur /health après 3 minutes"
