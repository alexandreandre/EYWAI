#!/usr/bin/env bash
# Copie la base et les fichiers de l'ancien Supabase (ANCIENNE_BASE_URL…) vers la VM.
# Méthode officielle Supabase : dumps de la CLI (rôles, schéma, données, historique des
# migrations), restaurés dans une base neuve ; puis les fichiers un par un.
#
# Usage : copier-donnees.sh                 base neuve seulement (refuse une base remplie)
#         copier-donnees.sh --ecraser       efface la base ET les fichiers de la VM d'abord
#                                           (répétition, ou bascule après une répétition)
#         copier-donnees.sh --fichiers-seuls  reprend la copie des fichiers interrompue
#
# Lecture seule côté ancien Supabase. Rien n'est jamais écrit là-bas.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/commun.sh"
charger_reglages
exporter_cles_supabase
preparer_tls   # certificat vérifié avant tout : sinon compose_martine s'arrêterait au milieu

mode="${1:-}"
case "$mode" in ""|--ecraser|--fichiers-seuls) ;; *) mourir "option inconnue : $mode";; esac
for v in ANCIENNE_BASE_URL ANCIEN_SUPABASE_URL ANCIENNE_SERVICE_KEY; do
  [ -n "${!v:-}" ] || mourir "$v vide dans $REGLAGES"
done
command -v supabase >/dev/null || mourir "CLI Supabase absente (installer.sh)"

travail="$MARTINE_RACINE/copie/derniere"
mkdir -p "$travail"; chmod 700 "$travail"
exec > >(tee -a "$MARTINE_RACINE/journaux/copie-$(date +%F).log") 2>&1

if [ "$mode" != "--fichiers-seuls" ]; then
  # 1. Base de la VM : neuve, ou effacée sur confirmation tapée
  demarrer_supabase
  if ! base_vide; then
    [ "$mode" = "--ecraser" ] || mourir "la base de la VM contient déjà des tables : relancer avec --ecraser pour tout effacer et recopier"
    echo
    echo "ATTENTION : la base ET les fichiers de Martine sur $(hostname -s) vont être effacés,"
    echo "puis remplacés par ceux de l'ancien Supabase."
    read -r -p "Taper « EFFACER $(hostname -s) » pour continuer : " reponse
    [ "$reponse" = "EFFACER $(hostname -s)" ] || mourir "abandon"
    prendre_verrou_donnees
    MARTINE_VERROU_TENU=1 "$DOSSIER_SCRIPTS/sauvegarder.sh" --avant-ecrasement || mourir "sauvegarde impossible : rien n'est effacé"
    dire "arrêt de Martine et de Supabase, effacement"
    # Martine d'abord : ses conteneurs sont branchés sur le réseau de Supabase.
    compose_martine down || true
    compose_supabase down -v
    sudo rm -rf "$SUPABASE_DIR/volumes/db/data" "$SUPABASE_DIR/volumes/storage"
    # Tous les services prêts (auth et storage créent leurs tables) avant de restaurer.
    demarrer_supabase
    base_vide || mourir "la base n'est pas vide après effacement"
  fi

  # 2. Dumps de l'ancienne base (rôles, schéma, données, historique des migrations)
  dire "2/5 dumps de l'ancienne base dans $travail"
  rm -f "$travail"/*.sql
  supabase_dump "$ANCIENNE_BASE_URL" -f "$travail/roles.sql" --role-only
  supabase_dump "$ANCIENNE_BASE_URL" -f "$travail/schema.sql"
  # Tables de Storage récentes, absentes du Supabase auto-hébergé (doc Supabase) :
  supabase_dump "$ANCIENNE_BASE_URL" -f "$travail/data.sql" --use-copy --data-only \
    -x storage.buckets_vectors -x storage.vector_indexes
  supabase_dump "$ANCIENNE_BASE_URL" -f "$travail/historique_schema.sql" --schema supabase_migrations
  supabase_dump "$ANCIENNE_BASE_URL" -f "$travail/historique_data.sql" --use-copy --data-only --schema supabase_migrations
  chmod 600 "$travail"/*.sql
  ls -lh "$travail"

  # 3. Restauration (une seule transaction : en cas d'échec, la base reste vide)
  dire "3/5 restauration dans la base de la VM"
  compose_martine stop api || true
  restaurer_dumps "$travail"
  dire "base restaurée"
fi

# 4. Fichiers : la liste vient de storage.objects (copiée avec les données)
dire "4/5 copie des fichiers"
psql_nouvelle -At -F $'\t' \
  -c "select bucket_id, name, coalesce(metadata->>'mimetype', '') from storage.objects order by bucket_id, name" \
  > "$travail/fichiers.tsv"
dire "$(wc -l < "$travail/fichiers.tsv") fichiers à copier"
[ "$mode" = "--fichiers-seuls" ] || rm -f "$travail/manifeste.jsonl" "$travail/absents.tsv"
touch "$travail/manifeste.jsonl"

lancer_copie() {
  compose_martine run --rm --no-deps -T \
    -v "$DOSSIER_SCRIPTS/copier_fichiers.py:/copie/copier_fichiers.py:ro" \
    -v "$travail:/copie/travail" \
    -e ANCIEN_SUPABASE_URL="$ANCIEN_SUPABASE_URL" \
    -e ANCIENNE_SERVICE_KEY="$ANCIENNE_SERVICE_KEY" \
    -e NOUVEAU_SUPABASE_URL=http://supabase-envoy:8000 \
    -e NOUVELLE_SERVICE_KEY="$SUPABASE_SERVICE_ROLE_KEY" \
    api python /copie/copier_fichiers.py /copie/travail/fichiers.tsv /copie/travail/manifeste.jsonl "$@"
}
lancer_copie || mourir "des fichiers n'ont pas été copiés : relancer « copier-donnees.sh --fichiers-seuls »"
lancer_copie --verifier || mourir "vérification des fichiers en échec"
if [ -s "$travail/absents.tsv" ]; then
  dire "ATTENTION : $(wc -l < "$travail/absents.tsv") fichiers sont fichés dans l'ancienne base mais absents de l'ancien stockage"
  dire "(déjà perdus avant la copie, rien à copier) : liste dans $travail/absents.tsv"
fi

# 5. Martine repart, puis comparaison des deux bases
dire "5/5 redémarrage de Martine et comparaison"
compose_martine up -d
"$DOSSIER_SCRIPTS/attendre-api.sh"
"$DOSSIER_SCRIPTS/comparer-bases.sh" || dire "écarts ci-dessus : normaux en répétition si l'ancien site a servi entre-temps ; le jour de la bascule, aucun"
dire "Copie terminée. Les dumps restent dans $travail : les effacer une fois la copie contrôlée."
