#!/usr/bin/env bash
# À lancer sur le Mac, VPN actif : met en ligne une branche ou un commit sur la VM.
# Mêmes gardes que deploy-test-env.yml : commit poussé, CI verte, version paie-AAAA-MM-JJ.N,
# migration seulement si on la nomme, étiquette posée seulement si tout a réussi.
#
# Usage : mettre-en-ligne.sh <branche|commit> [--migration AAAAMMJJHHMMSS_nom.sql]
# Variable : MARTINE_VM = nom SSH de la VM (défaut : martine-vm, à déclarer dans ~/.ssh/config)
set -euo pipefail

ref="${1:?usage : mettre-en-ligne.sh <branche|commit> [--migration fichier.sql]}"; shift
migration=""
while [ $# -gt 0 ]; do
  case "$1" in
    --migration) migration="${2:?nom de fichier attendu}"; shift 2 ;;
    *) echo "option inconnue : $1" >&2; exit 1 ;;
  esac
done
vm="${MARTINE_VM:-martine-vm}"
dire() { printf '%s  %s\n' "$(date '+%T')" "$*"; }
mourir() { dire "ERREUR : $*" >&2; exit 1; }

command -v gh >/dev/null || mourir "gh absent (brew install gh)"
racine="$(git rev-parse --show-toplevel)"
cd "$racine"

# 1. Commit poussé
git fetch --quiet origin --tags --force
commit="$(git rev-parse --verify --quiet "origin/$ref^{commit}" || git rev-parse --verify --quiet "$ref^{commit}" || true)"
[ -n "$commit" ] || mourir "$ref introuvable (ni origin/$ref, ni commit)"
[ -n "$(git branch -r --contains "$commit" 2>/dev/null)" ] || mourir "${commit:0:8} n'est sur aucune branche poussée : git push d'abord"
dire "commit ${commit:0:8} ($(git log -1 --format=%s "$commit"))"

if [ -n "$migration" ]; then
  git cat-file -e "$commit:supabase/migrations/$migration" 2>/dev/null \
    || mourir "supabase/migrations/$migration absent de ce commit"
fi

# 2. CI verte (même règle que le workflow : premier commit de la branche qui a une CI,
#    seuls des fichiers de documentation admis entre lui et le commit mis en ligne)
depot="$(gh repo view --json nameWithOwner --jq .nameWithOwner)"
ci_ref=""; run=""
for c in $(git rev-list --first-parent --max-count=40 "$commit"); do
  run="$(gh api "repos/$depot/actions/workflows/ci.yml/runs?head_sha=$c&per_page=50" \
    --jq '[.workflow_runs[]] | sort_by(.created_at) | last | .id // empty')"
  if [ -n "$run" ]; then ci_ref="$c"; break; fi
done
[ -n "$ci_ref" ] || mourir "aucune CI sur ce commit ni sur les 40 précédents"
if [ "$ci_ref" != "$commit" ]; then
  code="$(git diff --name-only "$ci_ref" "$commit" | grep -Ev '^docs/|\.md$' || true)"
  [ -z "$code" ] || mourir "pas de CI sur ce commit, et du code a changé depuis ${ci_ref:0:8} : $code"
fi
for i in $(seq 1 75); do
  etat="$(gh api "repos/$depot/actions/runs/$run" --jq '.status + " " + (.conclusion // "")')"
  case "$etat" in
    "completed success") dire "CI verte sur ${ci_ref:0:8}"; break ;;
    completed*) mourir "CI ${etat#completed } sur ${ci_ref:0:8} : pas de mise en ligne" ;;
  esac
  [ "$i" = 1 ] && dire "CI en cours sur ${ci_ref:0:8}, attente…"
  [ "$i" = 75 ] && mourir "CI toujours en cours après 25 minutes"
  sleep 20
done

# 3. Version
jour="$(TZ=Europe/Paris date +%Y-%m-%d)"
dernier="$(git tag -l "paie-$jour.*" | sed "s/^paie-$jour\.//" | sort -n | tail -1)"
version="paie-$jour.$(( ${dernier:-0} + 1 ))"
en_ligne="$(git tag -l 'paie-*' --sort=-creatordate | head -1)"
if [ -n "$en_ligne" ] && ! git merge-base --is-ancestor "$en_ligne" "$commit"; then
  dire "ATTENTION : ce commit ne contient pas $en_ligne, la dernière version mise en ligne."
  read -r -p "Ce qu'elle apportait disparaîtra. Continuer ? (oui/non) " r
  [ "$r" = "oui" ] || mourir "abandon"
fi
dire "version $version${migration:+, migration $migration}"

# 4. Sur la VM
ssh "$vm" "git -C /srv/martine/app fetch --quiet origin --tags --force"
ssh -t "$vm" "/srv/martine/outils/scripts/vm-mettre-a-jour.sh '$commit' '$version' '$migration'"

# 5. Étiquette, seulement après succès
git tag -a "$version" -m "Martine mise en ligne sur la VM depuis $ref" "$commit"
git push --quiet origin "refs/tags/$version"
dire "$version en ligne et étiquetée"
