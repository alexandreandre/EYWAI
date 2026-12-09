#!/usr/bin/env bash
# Construit et démarre l'API, le site et l'aiguilleur (Supabase doit tourner).
# Usage : demarrer.sh            construit depuis le code présent dans app/
#         demarrer.sh --sans-construire
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/commun.sh"
charger_reglages

[ -f "$MARTINE_RACINE/config/api.env" ] || mourir "config/api.env absent (exporter-reglages.sh depuis le Mac)"
chmod 600 "$MARTINE_RACINE/config/api.env"
docker inspect supabase-db >/dev/null 2>&1 || mourir "Supabase ne tourne pas (cd $SUPABASE_DIR && docker compose up -d)"

cd "$MARTINE_RACINE/app"
MARTINE_COMMIT="$(git rev-parse HEAD)"
MARTINE_VERSION="$(git describe --tags --exact-match --match 'paie-*' 2>/dev/null || echo "local-${MARTINE_COMMIT:0:8}")"
export MARTINE_COMMIT MARTINE_VERSION

if [ "${1:-}" != "--sans-construire" ]; then
  dire "construction $MARTINE_VERSION (${MARTINE_COMMIT:0:8})"
  compose_martine build
fi
compose_martine up -d --remove-orphans
"$DOSSIER_SCRIPTS/attendre-api.sh"
echo "$(date '+%F %T') $MARTINE_VERSION ${MARTINE_COMMIT:0:12}" >> "$MARTINE_RACINE/config/versions.log"
dire "Martine $MARTINE_VERSION en marche (aiguilleur sur ${AIGUILLEUR_ECOUTE:-8088})"
