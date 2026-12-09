#!/usr/bin/env bash
# Contrôle du matin : une alerte si la sauvegarde de la nuit manque, si le disque se remplit,
# ou (le dimanche) si un échantillon des sauvegardes ne se relit pas.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/commun.sh"
charger_reglages
export RESTIC_PASSWORD_FILE="$MARTINE_RACINE/config/restic.motdepasse"

problemes=()

temoin="$MARTINE_RACINE/sauvegardes/derniere-reussie-nuit"
if [ ! -f "$temoin" ]; then
  problemes+=("aucune sauvegarde de nuit réussie n'est enregistrée")
else
  age=$(( ($(date +%s) - $(stat -c %Y "$temoin")) / 3600 ))
  [ "$age" -lt 26 ] || problemes+=("dernière sauvegarde réussie il y a $age h ($(cat "$temoin"))")
fi

utilise="$(df --output=pcent "$MARTINE_RACINE" | tail -1 | tr -dc '0-9')"
[ "$utilise" -lt 85 ] || problemes+=("disque rempli à $utilise %")

if [ "$(date +%u)" = "7" ]; then
  for depot in "$RESTIC_DEPOT_LOCAL" ${RESTIC_DEPOT_DISTANT:+"$RESTIC_DEPOT_DISTANT"}; do
    restic -r "$depot" check --read-data-subset=5% >/dev/null 2>&1 \
      || problemes+=("relecture d'un échantillon en échec sur $depot")
  done
fi

if [ "${#problemes[@]}" -gt 0 ]; then
  corps="$(printf -- '- %s\n' "${problemes[@]}")"
  alerter "SAUVEGARDES À VÉRIFIER" "$corps"
  echo "$corps" >&2
  exit 1
fi
dire "sauvegardes à jour, disque à $utilise %"
