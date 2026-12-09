#!/usr/bin/env bash
# Envoie une alerte par mail (SMTP de reglages.env). Usage : alerte.sh "sujet" ["corps"]
# Sans destinataire réglé, écrit l'alerte dans le journal et sort sans erreur.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/commun.sh"
charger_reglages

sujet="[Martine $(hostname -s)] $1"
corps="${2:-}"

if [ -z "${ALERTE_DESTINATAIRES:-}" ] || [ -z "${ALERTE_SMTP_URL:-}" ]; then
  dire "ALERTE (aucun destinataire réglé) : $sujet"
  exit 0
fi

message="$(mktemp)"; netrc="$(mktemp)"
trap 'rm -f "$message" "$netrc"' EXIT
# Identifiants SMTP par un fichier 600, jamais sur la ligne de commande (visible dans ps).
hote="${ALERTE_SMTP_URL#*://}"; hote="${hote%%[:/]*}"
printf 'machine %s login %s password %s\n' "$hote" "$ALERTE_SMTP_UTILISATEUR" "$ALERTE_SMTP_MOTDEPASSE" > "$netrc"
chmod 600 "$netrc"
{
  printf 'From: %s\r\n' "$ALERTE_EXPEDITEUR"
  printf 'To: %s\r\n' "$ALERTE_DESTINATAIRES"
  printf 'Subject: =?UTF-8?B?%s?=\r\n' "$(printf '%s' "$sujet" | base64 | tr -d '\n')"
  printf 'Date: %s\r\n' "$(LC_ALL=C date -R)"
  printf 'MIME-Version: 1.0\r\nContent-Type: text/plain; charset=UTF-8\r\nContent-Transfer-Encoding: 8bit\r\n\r\n'
  printf '%s\n\n-- \n%s, %s\n' "$corps" "$(hostname -f 2>/dev/null || hostname)" "$(date '+%F %T')"
} > "$message"

rcpt=()
IFS=',' read -ra liste <<< "$ALERTE_DESTINATAIRES"
for d in "${liste[@]}"; do rcpt+=(--mail-rcpt "$(echo "$d" | xargs)"); done

curl --silent --show-error --ssl-reqd --max-time 60 \
  --url "$ALERTE_SMTP_URL" \
  --netrc-file "$netrc" \
  --mail-from "$ALERTE_EXPEDITEUR" "${rcpt[@]}" \
  --upload-file "$message"
dire "alerte envoyée : $sujet"
