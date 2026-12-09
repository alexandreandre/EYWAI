#!/usr/bin/env bash
# Sur la VM : met Martine à jour vers un commit déjà présent dans app/.
# Appelé par mettre-en-ligne.sh (depuis le Mac) ; se lance aussi à la main.
#
# Usage : vm-mettre-a-jour.sh COMMIT VERSION [MIGRATION.sql]
# Ordre : sauvegarde, construction (l'ancien Martine tourne encore), migration éventuelle,
# contrôles du schéma, bascule des conteneurs, /health. En cas d'échec après la migration,
# la version précédente est remise (le code ; la base garde la migration, qui est additive).
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/commun.sh"
charger_reglages

commit="${1:?commit attendu}"; version="${2:?version attendue}"; migration="${3:-}"
app="$MARTINE_RACINE/app"
historique="$MARTINE_RACINE/config/versions.log"
exec > >(tee -a "$MARTINE_RACINE/journaux/mise-en-ligne-$(date +%F).log") 2>&1

fin() {
  local code=$?
  [ "$code" -eq 0 ] || alerter "MISE EN LIGNE $version EN ÉCHEC" "Mise en ligne de $version (${commit:0:8}) en échec (code $code).
Journal : $MARTINE_RACINE/journaux/mise-en-ligne-$(date +%F).log"
}
trap fin EXIT

cd "$app"
git cat-file -e "$commit^{commit}" 2>/dev/null || mourir "commit $commit absent de $app (git fetch d'abord)"
precedente="$(tail -1 "$historique" 2>/dev/null | cut -d' ' -f3 || true)"
[ -n "$precedente" ] && dire "version en ligne : $precedente"

# 1. Sauvegarde
"$DOSSIER_SCRIPTS/sauvegarder.sh" --avant-mise-a-jour

# 2. Code et construction des images, pendant que l'ancienne version tourne
git checkout --quiet --detach "$commit"
export MARTINE_VERSION="$version" MARTINE_COMMIT="$commit"
dire "construction de $version"
compose_martine build

# 3. Migration nommée et contrôles du schéma (bloquants)
if [ -n "$migration" ]; then
  "$DOSSIER_SCRIPTS/appliquer-migration.sh" "$migration"
else
  "$DOSSIER_SCRIPTS/appliquer-migration.sh"
fi

# 4. Bascule des conteneurs, puis /health
compose_martine up -d --remove-orphans
if ! "$DOSSIER_SCRIPTS/attendre-api.sh"; then
  if [ -n "$precedente" ]; then
    dire "retour à $precedente"
    MARTINE_VERSION="$precedente" compose_martine up -d --no-build
  fi
  mourir "$version ne démarre pas : $precedente remise en ligne"
fi

echo "$(date '+%F %T') $version ${commit:0:12}" >> "$historique"
dire "Martine $version en ligne"

# Place disque : on garde les images des 5 dernières versions (retour arrière possible).
garder="$(awk '{print $3}' "$historique" | tac | awk '!vu[$0]++' | head -5)"
docker image ls --format '{{.Repository}}:{{.Tag}}' | grep -E '^martine-(api|site):' | while read -r image; do
  grep -qxF "${image#*:}" <<<"$garder" || docker image rm "$image" >/dev/null 2>&1 || true
done
docker builder prune -f --filter until=720h >/dev/null 2>&1 || true
