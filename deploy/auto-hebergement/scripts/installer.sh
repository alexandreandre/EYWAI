#!/usr/bin/env bash
# Installation de la machine, une fois. Se relance sans risque : chaque étape déjà faite est sautée.
#
# Avant (à la main, une fois) :
#   sudo mkdir -p /srv/martine && sudo chown "$USER": /srv/martine
#   git clone https://github.com/alexandreandre/EYWAI.git /srv/martine/app
#   cd /srv/martine/app && git checkout <branche qui contient deploy/auto-hebergement>
#   deploy/auto-hebergement/scripts/installer.sh
# Ensuite, tous les scripts se lancent depuis /srv/martine/outils/scripts.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/commun.sh"

VERSION_SUPABASE="self-hosted/v0.8.6"
# CLI Supabase fixée : « db dump --db-url » est déprécié dans la 3.x et doit disparaître en 4.
VERSION_CLI="3.5.0"

[ "$(id -u)" != "0" ] || mourir "lancer avec l'utilisateur d'exploitation (sudo est appelé quand il faut), pas root"
. /etc/os-release
case "${ID:-}" in ubuntu|debian) ;; *) mourir "système non prévu : ${PRETTY_NAME:-inconnu} (Ubuntu 24.04 ou Debian 12)";; esac

# 1. Dossiers
dire "1/8 dossiers sous $MARTINE_RACINE"
[ -d "$MARTINE_RACINE" ] && [ -w "$MARTINE_RACINE" ] || mourir "$MARTINE_RACINE absent ou non inscriptible (voir l'en-tête de ce script)"
mkdir -p "$MARTINE_RACINE"/{config,copie,sauvegardes,journaux}
chmod 700 "$MARTINE_RACINE/config" "$MARTINE_RACINE/copie" "$MARTINE_RACINE/sauvegardes" "$MARTINE_RACINE/journaux"

if [ ! -f "$REGLAGES" ]; then
  cp "$DOSSIER_DEPLOIEMENT/reglages.env.exemple" "$REGLAGES"
  chmod 600 "$REGLAGES"
  dire "Réglages créés : $REGLAGES"
  dire "Les remplir (noms de domaine au moins), puis relancer ce script."
  exit 0
fi
charger_reglages
for v in DOMAINE_SITE DOMAINE_API DOMAINE_FICHIERS; do
  case "${!v:-}" in ""|*example*) mourir "$v à renseigner dans $REGLAGES";; esac
done

# 2. Paquets et fuseau
dire "2/8 paquets (git, curl, jq, restic) et fuseau Europe/Paris"
sudo apt-get update -qq
sudo apt-get install -y -qq git curl jq restic ca-certificates openssl util-linux >/dev/null
sudo timedatectl set-timezone Europe/Paris || dire "fuseau non réglé (timedatectl absent) : le régler à la main"

# 3. Supabase auto-hébergé (installe aussi Docker s'il manque)
dire "3/8 Supabase $VERSION_SUPABASE dans $SUPABASE_DIR"
if [ ! -f "$SUPABASE_DIR/.env" ]; then
  setup="$(mktemp)"
  curl -fsSL "https://raw.githubusercontent.com/supabase/supabase/$VERSION_SUPABASE/docker/setup.sh" -o "$setup"
  (cd "$MARTINE_RACINE" && sh "$setup" -y --ref "$VERSION_SUPABASE" -p supabase)
  rm -f "$setup"
else
  dire "déjà installé"
fi

if ! docker info >/dev/null 2>&1; then
  sudo usermod -aG docker "$USER"
  mourir "$USER vient d'être ajouté au groupe docker : se déconnecter, se reconnecter, puis relancer ce script"
fi

# 4. Réglages de Supabase pour Martine
dire "4/8 réglages de Supabase"
env_sb="$SUPABASE_DIR/.env"
chmod 600 "$env_sb"
# Si setup.sh s'est arrêté avant de générer les secrets, .env garde ceux publiés sur GitHub.
if [ -f "$SUPABASE_DIR/.env.example" ]; then
  for cle in JWT_SECRET ANON_KEY SERVICE_ROLE_KEY POSTGRES_PASSWORD DASHBOARD_PASSWORD; do
    a="$({ grep -E "^$cle=" "$env_sb" || true; } | tail -1)"
    b="$({ grep -E "^$cle=" "$SUPABASE_DIR/.env.example" || true; } | tail -1)"
    if [ -z "$a" ] || [ "$a" = "$b" ]; then
      mourir "$cle a encore sa valeur d'exemple : effacer $SUPABASE_DIR (sudo rm -rf) et relancer installer.sh"
    fi
  done
fi
regler() {  # regler NOM valeur : remplace la ligne NOM=… ou l'ajoute
  if grep -qE "^$1=" "$env_sb"; then
    sed -i "s|^$1=.*$|$1=$2|" "$env_sb"
  else
    printf '%s=%s\n' "$1" "$2" >> "$env_sb"
  fi
}
regler SUPABASE_PUBLIC_URL "https://$DOMAINE_FICHIERS"
regler API_EXTERNAL_URL "https://$DOMAINE_FICHIERS/auth/v1"
regler SITE_URL "https://$DOMAINE_SITE"
# Les comptes sont créés par l'API avec la clé service : aucune inscription libre.
regler DISABLE_SIGNUP true
# Passerelle et base : sur la machine seulement. L'aiguilleur la joint par le réseau Docker.
regler API_GW_HTTP_PORT 127.0.0.1:8000
cp "$DOSSIER_DEPLOIEMENT/supabase/docker-compose.martine.yml" "$SUPABASE_DIR/docker-compose.martine.yml"
liste_compose="$({ grep -E '^COMPOSE_FILE=' "$env_sb" || true; } | cut -d= -f2-)"
case ":$liste_compose:" in
  *:docker-compose.martine.yml:*) ;;
  *) regler COMPOSE_FILE "${liste_compose:-docker-compose.yml}:docker-compose.martine.yml" ;;
esac

# 5. CLI Supabase (copie des données et sauvegardes au format de la doc Supabase)
dire "5/8 CLI Supabase"
if [ "$(supabase --version 2>/dev/null || true)" != "$VERSION_CLI" ]; then
  arch="$(dpkg --print-architecture)"
  url="$(curl -fsSL "https://api.github.com/repos/supabase/cli/releases/tags/v$VERSION_CLI" \
    | jq -r --arg a "_linux_${arch}.deb" '.assets[] | select(.name | endswith($a)) | .browser_download_url' | head -1)"
  [ -n "$url" ] || mourir "paquet de la CLI Supabase introuvable pour $arch"
  deb="$(mktemp --suffix=.deb)"
  curl -fsSL "$url" -o "$deb"
  sudo apt-get install -y -qq "$deb" >/dev/null
  rm -f "$deb"
fi
supabase --version

# 6. Mot de passe des sauvegardes
dire "6/8 mot de passe des sauvegardes"
if [ ! -f "$MARTINE_RACINE/config/restic.motdepasse" ]; then
  (umask 077; openssl rand -base64 48 | tr -d '\n' > "$MARTINE_RACINE/config/restic.motdepasse")
  dire "Mot de passe créé : $MARTINE_RACINE/config/restic.motdepasse"
  dire ">>> LE RECOPIER dans le coffre du client : sans lui, aucune sauvegarde ne se relit. <<<"
fi

# 7. Outils hors du dépôt : une mise en ligne change la version de app/, jamais celle des
# scripts qui la conduisent. Relancer installer.sh pour mettre les outils à jour.
dire "7/8 outils dans $MARTINE_RACINE/outils"
if [ "$DOSSIER_DEPLOIEMENT" != "$MARTINE_RACINE/outils" ]; then
  rm -rf "$MARTINE_RACINE/outils.nouveau"
  cp -a "$DOSSIER_DEPLOIEMENT" "$MARTINE_RACINE/outils.nouveau"
  rm -rf "$MARTINE_RACINE/outils"
  mv "$MARTINE_RACINE/outils.nouveau" "$MARTINE_RACINE/outils"
  git -C "$DOSSIER_DEPLOIEMENT" rev-parse HEAD > "$MARTINE_RACINE/outils/.commit" 2>/dev/null || echo inconnu > "$MARTINE_RACINE/outils/.commit"
fi

# 8. Démarrage de Supabase
dire "8/8 démarrage de Supabase (attente de tous les services)"
demarrer_supabase
dire "Installation terminée. Suite : config/api.env (exporter-reglages.sh depuis le Mac), puis $MARTINE_RACINE/outils/scripts/demarrer.sh"
