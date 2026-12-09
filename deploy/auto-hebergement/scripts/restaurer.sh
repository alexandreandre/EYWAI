#!/usr/bin/env bash
# Restaure une sauvegarde restic.
#
# Usage : restaurer.sh --lister [--distant]
#         restaurer.sh --extraire DOSSIER [--distant] [instantané]
#             sort la sauvegarde dans DOSSIER sans rien toucher (pour aller chercher une table
#             avec pg_restore dans base.dump, ou un fichier)
#         restaurer.sh --remplacer [--distant] [instantané]
#             remplace la base ET les fichiers de Martine par ceux de la sauvegarde
#             (confirmation tapée ; une sauvegarde de l'état présent est faite d'abord)
# instantané : identifiant restic (8 caractères) ; par défaut, le plus récent.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/commun.sh"
charger_reglages
exporter_cles_supabase
export RESTIC_PASSWORD_FILE="$MARTINE_RACINE/config/restic.motdepasse"

action="${1:-}"; shift || true
depot="$RESTIC_DEPOT_LOCAL"; cible=""; instantane="latest"
while [ $# -gt 0 ]; do
  case "$1" in
    --distant) depot="${RESTIC_DEPOT_DISTANT:?RESTIC_DEPOT_DISTANT vide}"; shift ;;
    -*) mourir "option inconnue : $1" ;;
    *) if [ "$action" = "--extraire" ] && [ -z "$cible" ]; then cible="$1"; else instantane="$1"; fi; shift ;;
  esac
done

case "$action" in
  --lister)
    restic -r "$depot" snapshots
    ;;

  --extraire)
    [ -n "$cible" ] || mourir "donner le dossier de sortie"
    [ ! -e "$cible" ] || [ -z "$(ls -A "$cible")" ] || mourir "$cible n'est pas vide"
    mkdir -p "$cible"; chmod 700 "$cible"
    restic -r "$depot" restore "$instantane" --target "$cible"
    dire "Sauvegarde extraite dans $cible. Base brute : $(find "$cible" -name base.dump | head -1)"
    dire "Exemple : pg_restore --list base.dump ; pg_restore -t nom_table -f table.sql base.dump"
    ;;

  --remplacer)
    restic -r "$depot" snapshots "$instantane"
    echo
    echo "ATTENTION : la base ET les fichiers de Martine sur $(hostname -s) vont être remplacés"
    echo "par la sauvegarde ci-dessus. Tout ce qui a été saisi depuis sera perdu."
    read -r -p "Taper « RESTAURER $(hostname -s) » pour continuer : " reponse
    [ "$reponse" = "RESTAURER $(hostname -s)" ] || mourir "abandon"

    travail="$MARTINE_RACINE/copie/restauration"
    sudo rm -rf "$travail"; mkdir -p "$travail"; chmod 700 "$travail"
    restic -r "$depot" restore "$instantane" --target "$travail" \
      --include "$MARTINE_RACINE/sauvegardes/dumps" --include "$SUPABASE_DIR/volumes/storage"
    dumps="$travail$MARTINE_RACINE/sauvegardes/dumps"
    [ -s "$dumps/data.sql" ] || mourir "la sauvegarde ne contient pas de dumps lisibles"

    "$DOSSIER_SCRIPTS/sauvegarder.sh" --avant-restauration || mourir "sauvegarde de l'état présent impossible : rien n'est remplacé"

    dire "arrêt de Martine, base et fichiers remis à neuf"
    # Martine d'abord : ses conteneurs sont branchés sur le réseau de Supabase.
    compose_martine down || true
    compose_supabase down -v
    sudo rm -rf "$SUPABASE_DIR/volumes/db/data" "$SUPABASE_DIR/volumes/storage"
    sudo mkdir -p "$SUPABASE_DIR/volumes/storage"
    if [ -d "$travail$SUPABASE_DIR/volumes/storage" ]; then
      sudo cp -a "$travail$SUPABASE_DIR/volumes/storage/." "$SUPABASE_DIR/volumes/storage/"
    fi
    compose_supabase up -d
    for _ in $(seq 1 60); do
      [ "$(docker inspect --format '{{.State.Health.Status}}' supabase-db 2>/dev/null)" = "healthy" ] && break
      sleep 5
    done
    base_vide || mourir "la base n'est pas vide après remise à neuf"

    restaurer_dumps "$dumps"
    compose_martine up -d
    "$DOSSIER_SCRIPTS/attendre-api.sh"
    sudo rm -rf "$travail"
    dire "Restauration terminée ($instantane). Vérifier quelques bulletins et fichiers dans Martine."
    ;;

  *)
    sed -n '2,12p' "$0"; exit 1 ;;
esac
