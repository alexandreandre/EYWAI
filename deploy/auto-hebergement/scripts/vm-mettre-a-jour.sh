#!/usr/bin/env bash
# Sur la VM : met Martine à jour vers un commit déjà présent dans app/.
# Lancé détaché par mettre-en-ligne.sh (depuis le Mac) : une coupure du VPN ne l'interrompt pas.
# Se lance aussi à la main.
#
# Usage : vm-mettre-a-jour.sh COMMIT VERSION [MIGRATION.sql]
# Journal : journaux/mise-en-ligne-VERSION.log ; à la fin, VERSION.fin contient le code de sortie.
# Ordre : sauvegarde, construction (l'ancien Martine tourne encore), migration éventuelle,
# contrôles du schéma, bascule des conteneurs, /health de l'API et page du site.
# Si la nouvelle version ne répond pas, la précédente est remise et vérifiée (le code ; la base
# garde la migration, qui doit rester compatible avec la version précédente).
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/commun.sh"
charger_reglages

commit="${1:?commit attendu}"; version="${2:?version attendue}"; migration="${3:-}"
app="$MARTINE_RACINE/app"
historique="$MARTINE_RACINE/config/versions.log"
journal="$MARTINE_RACINE/journaux/mise-en-ligne-$version.log"
exec >> "$journal" 2>&1

fin() {
  local code=$?
  echo "$code" > "$journal.fin"
  [ "$code" -eq 0 ] || alerter "MISE EN LIGNE $version EN ÉCHEC" "Mise en ligne de $version (${commit:0:8}) en échec (code $code).
Journal : $journal"
}
trap fin EXIT

# Une seule mise en ligne à la fois (elles partagent app/).
exec 7>"$MARTINE_RACINE/journaux/.verrou-mise-en-ligne"
flock -n 7 || mourir "une autre mise en ligne est en cours"

cd "$app"
git cat-file -e "$commit^{commit}" 2>/dev/null || mourir "commit $commit absent de $app (git fetch d'abord)"
precedente="$(tail -1 "$historique" 2>/dev/null | cut -d' ' -f3 || true)"
commit_precedent="$(tail -1 "$historique" 2>/dev/null | cut -d' ' -f4 || true)"
dire "mise en ligne de $version (${commit:0:8}) ; version en ligne : ${precedente:-aucune}"

# 1. Sauvegarde
"$DOSSIER_SCRIPTS/sauvegarder.sh" --avant-mise-a-jour

# 2. Code et construction des images, pendant que l'ancienne version tourne
git checkout --quiet --detach "$commit"
export MARTINE_VERSION="$version" MARTINE_COMMIT="$commit"
dire "construction de $version"
compose_martine build

# 3. Migration nommée et contrôles du schéma (bloquants)
MARTINE_SAUVEGARDE_FAITE=1 "$DOSSIER_SCRIPTS/appliquer-migration.sh" ${migration:+"$migration"}

# 4. Bascule des conteneurs, puis vérification de l'API et du site
compose_martine up -d --remove-orphans
if ! "$DOSSIER_SCRIPTS/attendre-api.sh"; then
  [ -n "$precedente" ] || mourir "$version ne démarre pas, et aucune version précédente connue"
  dire "$version ne répond pas : retour à $precedente"
  git checkout --quiet --detach "$commit_precedent"
  MARTINE_VERSION="$precedente" MARTINE_COMMIT="$commit_precedent" compose_martine up -d --no-build --remove-orphans
  if "$DOSSIER_SCRIPTS/attendre-api.sh"; then
    mourir "$version ne démarre pas : $precedente est remise en ligne et répond"
  fi
  mourir "$version ne démarre pas, ET le retour à $precedente ne répond pas : intervenir"
fi

echo "$(date '+%F %T') $version ${commit:0:12}" >> "$historique"
dire "Martine $version en ligne"

# Place disque : on garde les images des 5 dernières versions (retour arrière possible).
garder="$(awk '{print $3}' "$historique" | tac | awk '!vu[$0]++' | head -5)"
docker image ls --format '{{.Repository}}:{{.Tag}}' | grep -E '^martine-(api|site):' | while read -r image; do
  grep -qxF "${image#*:}" <<<"$garder" || docker image rm "$image" >/dev/null 2>&1 || true
done
docker builder prune -f --filter until=720h >/dev/null 2>&1 || true
