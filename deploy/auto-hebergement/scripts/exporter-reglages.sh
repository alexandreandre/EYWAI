#!/usr/bin/env bash
# À lancer sur le Mac (gcloud connecté). Recopie les variables du service Cloud Run
# de la vraie paie dans un fichier api.env pour la VM, sans les adresses ni les clés
# Supabase, que la VM fournit elle-même. Lecture seule côté Google Cloud.
#
# Usage : exporter-reglages.sh /chemin/api.env [service] [région]
# Puis :  scp /chemin/api.env vm:/srv/martine/config/api.env && rm /chemin/api.env
set -euo pipefail

sortie="${1:?usage : exporter-reglages.sh /chemin/api.env [service] [région]}"
service="${2:-sirh-backend-test}"
region="${3:-europe-west1}"

command -v gcloud >/dev/null || { echo "gcloud absent" >&2; exit 1; }
command -v jq >/dev/null || { echo "jq absent (brew install jq)" >&2; exit 1; }
[ ! -e "$sortie" ] || { echo "$sortie existe déjà : le supprimer d'abord" >&2; exit 1; }

json="$(gcloud run services describe "$service" --region "$region" --format=json)"

# Une variable tirée de Secret Manager ne se recopie pas ainsi : on s'arrête.
secrets="$(jq -r '.spec.template.spec.containers[0].env[]? | select(.valueFrom != null) | .name' <<<"$json")"
if [ -n "$secrets" ]; then
  echo "Variables lues dans Secret Manager, à recopier à la main : $secrets" >&2
  exit 1
fi

# Fournies par la VM (compose.martine.yml) ou propres à Cloud Run.
ignorees='^(SUPABASE_URL|SUPABASE_KEY|SUPABASE_SERVICE_KEY|SUPABASE_SERVICE_ROLE_KEY|FRONTEND_URL|ALLOWED_ORIGINS_EXTRA|PORT|MARTINE_VERSION|MARTINE_COMMIT|K_SERVICE|K_REVISION|K_CONFIGURATION)$'

(umask 077; : > "$sortie")
{
  echo "# Variables de l'API, recopiées de Cloud Run ($service) le $(date '+%F %T')."
  echo "# Valeurs entre apostrophes : lues telles quelles par docker compose."
} >> "$sortie"

n=0
while IFS= read -r ligne; do
  nom="${ligne%%=*}"; valeur="${ligne#*=}"
  [[ "$nom" =~ $ignorees ]] && continue
  case "$valeur" in
    *"'"*|*$'\n'*) echo "Valeur de $nom avec apostrophe ou saut de ligne : à recopier à la main" >&2; rm -f "$sortie"; exit 1 ;;
  esac
  printf "%s='%s'\n" "$nom" "$valeur" >> "$sortie"
  n=$((n + 1))
done < <(jq -r '.spec.template.spec.containers[0].env[]? | "\(.name)=\(.value // "")"' <<<"$json")

# Clé de chiffrement des secrets saisis dans Martine (clé Quadra…). Absente sur Cloud Run :
# on en crée une. Si Cloud Run en reçoit une avant la bascule, c'est elle qui sera recopiée.
if ! grep -q '^SECRET_ENCRYPTION_KEY=' "$sortie"; then
  printf "SECRET_ENCRYPTION_KEY='%s'\n" "$(openssl rand -base64 48 | tr -d '\n')" >> "$sortie"
  echo "SECRET_ENCRYPTION_KEY absente sur Cloud Run : une nouvelle est créée."
fi

for attendu in APP_ENV EMAIL_FORCE_REDIRECT_TO; do
  grep -q "^$attendu=" "$sortie" || echo "ATTENTION : $attendu absent du service $service" >&2
done

echo "$n variables écrites dans $sortie (droits 600)."
echo "APP_ENV : $(grep '^APP_ENV=' "$sortie" | cut -d= -f2-)"
