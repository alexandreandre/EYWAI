#!/usr/bin/env bash
# Restaure une sauvegarde restic.
#
# Usage : restaurer.sh --lister [--distant]
#         restaurer.sh --extraire DOSSIER [--distant] [instantané]
#             sort la sauvegarde dans DOSSIER sans rien toucher (pour aller chercher une table
#             avec pg_restore dans base.dump, ou un fichier)
#         restaurer.sh --remplacer INSTANTANÉ [--distant] [--sans-sauvegarde]
#             remplace la base ET les fichiers de Martine par ceux de la sauvegarde.
#             Confirmation tapée ; une sauvegarde de l'état présent est faite d'abord, sauf
#             --sans-sauvegarde (base hors d'usage). L'état présent est mis de côté, pas effacé :
#             il est remis en place si la restauration échoue.
# instantané : identifiant restic (8 caractères, voir --lister). Obligatoire pour --remplacer.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/commun.sh"
charger_reglages
exporter_cles_supabase
export RESTIC_PASSWORD_FILE="$MARTINE_RACINE/config/restic.motdepasse"

action="${1:-}"; shift || true
depot="$RESTIC_DEPOT_LOCAL"; cible=""; instantane=""; sans_sauvegarde=""
while [ $# -gt 0 ]; do
  case "$1" in
    --distant) depot="${RESTIC_DEPOT_DISTANT:?RESTIC_DEPOT_DISTANT vide}"; shift ;;
    --sans-sauvegarde) sans_sauvegarde=1; shift ;;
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
    restic -r "$depot" restore "${instantane:-latest}" --target "$cible"
    dire "Sauvegarde extraite dans $cible. Base brute : $(find "$cible" -name base.dump | head -1)"
    dire "Exemple : pg_restore --list base.dump ; pg_restore -t nom_table -f table.sql base.dump"
    ;;

  --remplacer)
    [ -n "$instantane" ] || mourir "donner l'identifiant de la sauvegarde (restaurer.sh --lister)"
    restic -r "$depot" snapshots "$instantane"
    echo
    echo "ATTENTION : la base ET les fichiers de Martine sur $(hostname -s) vont être remplacés"
    echo "par la sauvegarde ci-dessus. Tout ce qui a été saisi depuis sera perdu."
    read -r -p "Taper « RESTAURER $(hostname -s) » pour continuer : " reponse
    [ "$reponse" = "RESTAURER $(hostname -s)" ] || mourir "abandon"

    prendre_verrou_donnees
    travail="$MARTINE_RACINE/copie/restauration"
    sudo rm -rf "$travail"; mkdir -p "$travail"; chmod 700 "$travail"
    restic -r "$depot" restore "$instantane" --target "$travail" \
      --include "$MARTINE_RACINE/sauvegardes/dumps" --include "$SUPABASE_DIR/volumes/storage"
    dumps="$travail$MARTINE_RACINE/sauvegardes/dumps"
    [ -s "$dumps/data.sql" ] || mourir "la sauvegarde ne contient pas de dumps lisibles"
    dire "taille des données de la sauvegarde : $(du -h "$dumps/data.sql" | cut -f1)"

    if [ -z "$sans_sauvegarde" ]; then
      MARTINE_VERROU_TENU=1 "$DOSSIER_SCRIPTS/sauvegarder.sh" --avant-restauration \
        || mourir "sauvegarde de l'état présent impossible : rien n'est remplacé (--sans-sauvegarde si la base est hors d'usage)"
    fi

    # Certificat vérifié avant de toucher aux données : sinon compose_martine s'arrêterait
    # au milieu du remplacement, ou de sa remise en place.
    preparer_tls

    # L'état présent est mis de côté. En cas d'échec, il revient tel quel.
    cote="$SUPABASE_DIR/volumes/avant-restauration-$(date +%Y%m%d-%H%M%S)"
    remettre() {
      local code=$?
      [ "$code" -eq 0 ] && return
      dire "ÉCHEC de la restauration : remise en place de l'état d'avant ($cote)"
      compose_martine down || true
      compose_supabase down -v || true
      sudo rm -rf "$SUPABASE_DIR/volumes/db/data" "$SUPABASE_DIR/volumes/storage"
      [ -d "$cote/data" ] && sudo mv "$cote/data" "$SUPABASE_DIR/volumes/db/data"
      [ -d "$cote/storage" ] && sudo mv "$cote/storage" "$SUPABASE_DIR/volumes/storage"
      demarrer_supabase || true
      compose_martine up -d || true
      alerter "RESTAURATION EN ÉCHEC" "La restauration de $instantane a échoué ; l'état d'avant a été remis en place. Vérifier Martine."
    }
    trap remettre EXIT

    dire "arrêt de Martine ; base et fichiers présents mis de côté dans $cote"
    compose_martine down || true      # ses conteneurs sont branchés sur le réseau de Supabase
    compose_supabase down -v
    sudo mkdir -p "$cote"
    [ -d "$SUPABASE_DIR/volumes/db/data" ] && sudo mv "$SUPABASE_DIR/volumes/db/data" "$cote/data"
    [ -d "$SUPABASE_DIR/volumes/storage" ] && sudo mv "$SUPABASE_DIR/volumes/storage" "$cote/storage"
    sudo mkdir -p "$SUPABASE_DIR/volumes/storage"
    if [ -d "$travail$SUPABASE_DIR/volumes/storage" ]; then
      sudo cp -a "$travail$SUPABASE_DIR/volumes/storage/." "$SUPABASE_DIR/volumes/storage/"
    fi
    demarrer_supabase
    base_vide || mourir "la base n'est pas vide après remise à neuf"

    restaurer_dumps "$dumps"
    compose_martine up -d
    "$DOSSIER_SCRIPTS/attendre-api.sh"
    trap - EXIT
    sudo rm -rf "$travail"
    dire "Restauration terminée ($instantane). Vérifier quelques bulletins et fichiers dans Martine."
    dire "L'état d'avant reste dans $cote : l'effacer (sudo rm -rf) une fois la restauration vérifiée."
    ;;

  *)
    sed -n '2,13p' "$0"; exit 1 ;;
esac
