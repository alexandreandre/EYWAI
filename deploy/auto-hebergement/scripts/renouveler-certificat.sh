#!/usr/bin/env bash
# Après avoir remplacé le certificat HTTPS et sa clé (config/tls/ ou TLS_CERTIFICAT / TLS_CLE) :
# vérifie le nouveau couple, refait confiance.pem, redémarre l'aiguilleur et l'API (un conteneur
# ne relit ses fichiers montés qu'à son démarrage), puis contrôle Martine.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/commun.sh"
charger_reglages

preparer_tls
dire "certificat : $(openssl x509 -in "$TLS_CERTIFICAT" -noout -subject -enddate | tr '\n' ' ')"
docker restart martine-aiguilleur-1 martine-api-1 >/dev/null
"$DOSSIER_SCRIPTS/attendre-api.sh"
servi="$(openssl s_client -connect 127.0.0.1:443 -servername "$DOMAINE" </dev/null 2>/dev/null | openssl x509 -noout -fingerprint -sha256)"
[ "$servi" = "$(openssl x509 -in "$TLS_CERTIFICAT" -noout -fingerprint -sha256)" ] \
  || mourir "l'aiguilleur ne sert pas le nouveau certificat ($servi)"
dire "nouveau certificat en service"
