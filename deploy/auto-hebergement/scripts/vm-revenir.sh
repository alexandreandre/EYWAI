#!/usr/bin/env bash
# Sur la VM : remet en ligne une version précédente, à partir de ses images déjà construites.
# Usage : vm-revenir.sh                 liste les versions passées
#         vm-revenir.sh paie-AAAA-MM-JJ.N
# Le code seul revient : la base n'est pas touchée (une migration déjà passée reste).
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/commun.sh"
charger_reglages
historique="$MARTINE_RACINE/config/versions.log"

version="${1:-}"
if [ -z "$version" ]; then
  echo "Versions mises en ligne (date, version, commit) :"
  tail -20 "$historique" 2>/dev/null || echo "  aucune"
  echo "Images présentes :"
  # Docker retire les espaces de tête du format : on filtre, puis on indente.
  docker image ls --format '{{.Repository}}:{{.Tag}}  {{.CreatedSince}}' | grep -E '^martine-(api|site):' | sed 's/^/  /' || true
  exit 0
fi

ligne="$(grep " $version " "$historique" | tail -1 || true)"
[ -n "$ligne" ] || mourir "$version absente de $historique"
commit="$(echo "$ligne" | cut -d' ' -f4)"
for image in martine-api martine-site; do
  docker image inspect "$image:$version" >/dev/null 2>&1 || mourir "image $image:$version effacée : relancer une mise en ligne de ce commit ($commit)"
done

git -C "$MARTINE_RACINE/app" checkout --quiet --detach "$commit"
MARTINE_VERSION="$version" MARTINE_COMMIT="$commit" compose_martine up -d --no-build
"$DOSSIER_SCRIPTS/attendre-api.sh"
echo "$(date '+%F %T') $version $commit retour" >> "$historique"
dire "Martine revenue à $version"
