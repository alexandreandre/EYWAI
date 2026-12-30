#!/bin/bash
# Installe les dépendances des sessions Claude Code dans le cloud (téléphone,
# claude.ai/code). Lancé par le hook SessionStart de .claude/settings.json.
#
# Ne fait rien sur un poste : CLAUDE_CODE_REMOTE n'y vaut jamais « true ».
#
# Reproduit l'environnement de la CI bloquante (.github/workflows/ci.yml) pour
# que l'agent puisse lancer les mêmes vérifications avant de pousser :
# - bibliothèques système de weasyprint (cairo, pango), chargées à l'import ;
# - Python 3.11 et requirements backend dans backend/.venv (chemin attendu
#   aussi par les hooks git de .husky) ;
# - dépendances du frontend (npm ci).
# Chaque étape est sautée tant que ses fichiers d'entrée n'ont pas changé
# depuis la dernière installation réussie. Un échec n'empêche pas la session
# de démarrer : il est signalé et l'agent le voit.

[ "${CLAUDE_CODE_REMOTE:-}" = "true" ] || exit 0
cd "${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}" || exit 0

log() { echo "[claude-cloud-setup] $*"; }
echecs=""

SUDO=""
[ "$(id -u)" = "0" ] || SUDO="sudo"

# 1) Paquets système
if ! dpkg -s libpangocairo-1.0-0 >/dev/null 2>&1; then
  log "paquets système (cairo, pango)…"
  if ! { $SUDO apt-get update -qq &&
         $SUDO apt-get install -y -qq --no-install-recommends \
           libcairo2 libpango-1.0-0 libpangocairo-1.0-0 libgobject-2.0-0; } >/dev/null 2>&1; then
    echecs="$echecs paquets-systeme"
  fi
fi

# 2) Backend
empreinte=backend/.venv/.claude-cloud-setup.sha256
if ! sha256sum --check --status "$empreinte" 2>/dev/null; then
  rm -f "$empreinte"
  log "backend : Python 3.11 et requirements…"
  if { [ -x backend/.venv/bin/python ] || uv venv --quiet --python 3.11 backend/.venv; } &&
     uv pip install --quiet --python backend/.venv/bin/python \
       -r backend/requirements.txt -r backend/requirements-dev.txt; then
    sha256sum scripts/claude-cloud-setup.sh backend/requirements.txt \
      backend/requirements-dev.txt > "$empreinte"
  else
    echecs="$echecs backend"
  fi
fi

# 3) Frontend
# La plupart des paquets de frontend/package-lock.json pointent vers
# registry.npmmirror.com, que le réseau des sessions cloud n'autorise pas.
# --replace-registry-host les télécharge depuis le registre de frontend/.npmrc
# (registry.npmjs.org) ; les sommes d'intégrité du lockfile restent vérifiées.
empreinte=frontend/node_modules/.claude-cloud-setup.sha256
if ! sha256sum --check --status "$empreinte" 2>/dev/null; then
  rm -f "$empreinte"
  log "frontend : npm ci…"
  if (cd frontend && npm ci --no-audit --no-fund --loglevel=error \
        --replace-registry-host=registry.npmmirror.com >/dev/null); then
    sha256sum scripts/claude-cloud-setup.sh frontend/package.json \
      frontend/package-lock.json > "$empreinte"
  else
    echecs="$echecs frontend"
  fi
fi

if [ -n "$echecs" ]; then
  log "ÉCHEC :$echecs. Les vérifications concernées ne pourront pas tourner ; le dire dans la PR."
else
  log "prêt. Vérifications : voir « Vérifier avant de pousser » dans CLAUDE.md."
fi
exit 0
