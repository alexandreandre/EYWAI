#!/usr/bin/env bash
# Lance une tâche planifiée de Martine (scripts du backend) dans un conteneur de l'API,
# comme le font aujourd'hui les workflows GitHub planifiés. Alerte par mail en cas d'échec.
#
# Usage : tache.sh taux [--force]      mise à jour mensuelle des taux (rates-monthly-sync.yml)
#         tache.sh exports             exports programmés (scheduled-exports-dispatch.yml)
#         tache.sh medailles           médailles du travail (work-medals-scan.yml)
#         tache.sh conventions         conventions collectives KALI (collective-agreements-kali-sync.yml)
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/commun.sh"
charger_reglages

nom="${1:-}"; shift || true
case "$nom" in
  taux)        script=scripts/run_monthly_rates_sync.py ;;
  exports)     script=scripts/run_scheduled_exports.py ;;
  medailles)   script=scripts/scan_work_medals.py ;;
  conventions) script=scripts/sync_cc_kali.py ;;
  *) sed -n '2,8p' "$0"; exit 1 ;;
esac

fin() {
  local code=$?
  [ "$code" -eq 0 ] || alerter "TÂCHE « $nom » EN ÉCHEC" "La tâche « $nom » ($script) a échoué (code $code).
Journal : $MARTINE_RACINE/journaux/tache-$nom-$(date +%F).log"
}
trap fin EXIT

exec 9>"$MARTINE_RACINE/journaux/.verrou-$nom"
flock -n 9 || mourir "la tâche « $nom » tourne déjà"

dire "tâche « $nom » : $script $*"
# Les workflows donnent la clé service aussi sous SUPABASE_KEY : on fait de même.
exporter_cles_supabase
compose_martine run --rm --no-deps -T \
  -e SUPABASE_KEY="$SUPABASE_SERVICE_ROLE_KEY" \
  api python "$script" "$@"
dire "tâche « $nom » terminée"
