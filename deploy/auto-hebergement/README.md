# Martine sur un serveur à soi

Ce dossier installe Martine sur une machine Linux (Ubuntu 24.04 ou Debian 12) avec Docker, puis y copie les données du Supabase actuel :

- **Supabase auto-hébergé** : installation officielle, version fixée (`self-hosted/v0.8.6`, Postgres 17.6) ;
- **l'API et le site** : les mêmes `backend/Dockerfile` et `frontend/Dockerfile` que sur Cloud Run ;
- **un aiguilleur** (nginx) qui sert Martine en HTTPS sur un seul nom (`DOMAINE`) et envoie chaque chemin vers son service : `/api/` vers l'API, `/storage|auth|rest/v1/` vers Supabase, le reste vers le site.

Le code de Martine ne change pas : seules les adresses et les clés changent.

## Où tout se range sur la machine

```
/srv/martine/
  app/          ce dépôt (git) : le code construit, à la version mise en ligne
  outils/       copie de ce dossier (scripts) : ne bouge pas quand app/ change de version
  supabase/     Supabase auto-hébergé (fichiers officiels + son .env généré)
  config/       reglages.env, api.env, restic.motdepasse, versions.log   (droits 600, jamais dans git)
                tls/ : certificat.pem, cle.pem (et confiance.pem, refait à chaque lancement)
  copie/        travail d'une copie de données (à effacer une fois contrôlée)
  sauvegardes/  dépôt restic local
  journaux/     journaux des tâches planifiées et des mises en ligne
```

## Déroulé

Première fois, sur la VM :

```sh
sudo mkdir -p /srv/martine && sudo chown "$USER": /srv/martine
git clone https://github.com/alexandreandre/EYWAI.git /srv/martine/app
cd /srv/martine/app && git checkout <branche qui contient ce dossier>
deploy/auto-hebergement/scripts/installer.sh      # crée config/reglages.env et s'arrête
nano /srv/martine/config/reglages.env              # DOMAINE, ancien Supabase, sauvegardes, alertes
deploy/auto-hebergement/scripts/installer.sh      # installe tout (se relance sans risque)
```

Ensuite, tout se lance depuis `/srv/martine/outils/scripts/` (noté `O/`) :

| Quand | Où | Commande |
|---|---|---|
| Une fois | Mac | `scripts/exporter-reglages.sh /tmp/api.env`, puis `scp` vers `config/api.env` sur la VM et effacement sur le Mac |
| Une fois | VM | `O/demarrer.sh` (construit et démarre l'API, le site et l'aiguilleur) |
| Répétition | VM | `O/copier-donnees.sh` (base neuve), ou `O/copier-donnees.sh --ecraser` (nouvelle répétition) |
| Bascule | VM | ancien site figé, puis `O/copier-donnees.sh --ecraser` : la comparaison des bases doit dire « Aucun écart » |
| Bascule | VM | `crontab /srv/martine/outils/crontab.exemple` (sauvegardes, contrôle, taux) |
| Bascule, une fois tout vérifié | VM | vider `ANCIENNE_BASE_URL`, `ANCIEN_SUPABASE_URL` et `ANCIENNE_SERVICE_KEY` dans `reglages.env` (sinon ce mot de passe reste 5 ans dans les sauvegardes) |
| Chaque mise en ligne | Mac, VPN actif | `scripts/mettre-en-ligne.sh <branche ou commit> [--migration AAAAMMJJHHMMSS_nom.sql]` |
| Retour à une version | VM | `O/vm-revenir.sh` (liste), puis `O/vm-revenir.sh paie-AAAA-MM-JJ.N` |
| Sauvegarde à la main | VM | `O/sauvegarder.sh --avant-<motif>` |
| Nouveau certificat HTTPS | VM | remplacer `config/tls/certificat.pem` et `cle.pem`, puis `O/renouveler-certificat.sh` |
| Restauration | VM | `O/restaurer.sh --lister`, puis `--extraire DOSSIER [instantané]` ou `--remplacer INSTANTANÉ [--sans-sauvegarde]` |
| Tâche à la main | VM | `O/tache.sh taux [--force]` |
| Mise à jour des outils | VM | `git -C /srv/martine/app checkout <commit>` puis `deploy/auto-hebergement/scripts/installer.sh` |

## Garde-fous

- **Mode test conservé** : `APP_ENV=test` et `EMAIL_FORCE_REDIRECT_TO` passent tels quels depuis Cloud Run. En `prod`, les mails partent vraiment aux salariés, et la signature électronique comme le dépôt DSN se débloquent : c'est la mise en service, une décision à part.
- **Migrations SQL** : jamais appliquées d'office. Seule celle qu'on nomme passe, dans une seule transaction avec son inscription au registre et le contrôle des déclencheurs, comme le fait aujourd'hui `deploy-test-env.yml`. Les contrôles du schéma passent à chaque mise en ligne.
- **Mise en ligne** : commit poussé et CI verte exigés ; elle tourne détachée sur la VM (une coupure du VPN ne l'interrompt pas), une seule à la fois ; sauvegarde d'abord ; les nouvelles images se construisent pendant que l'ancienne version tourne ; si l'API (`/health`) ou le site ne répond pas, la précédente est remise et vérifiée. L'étiquette `paie-…` n'est posée qu'après succès. Les images des 5 dernières versions sont gardées. Une migration qui contient elle-même `BEGIN`/`COMMIT` est refusée (elle casserait la transaction unique).
- **Ports** : Postgres et la passerelle Supabase n'écoutent que sur `127.0.0.1`. Seul l'aiguilleur écoute sur le réseau : 443 (HTTPS) et 80 (renvoi vers le 443). Un nom autre que `DOMAINE` est refusé. De Supabase, seules les API `storage`, `auth` et `rest` passent ; le tableau de bord ne s'ouvre que par un tunnel SSH (`ssh -L 8000:127.0.0.1:8000 martine-vm`). Qui joint la machine (VPN, réseau) se règle chez le client. Docker passe devant ufw : une règle ufw sur la VM ne filtre pas les ports 80 et 443 publiés par Docker (filtrer dans la chaîne `DOCKER-USER`, ou en amont).
- **Copie des données** : lecture seule côté ancien Supabase. `copier-donnees.sh` refuse d'écrire dans une base déjà remplie, sauf avec `--ecraser`, une confirmation tapée et une sauvegarde de l'état présent. La restauration se fait en une seule transaction (registre des migrations compris), après le démarrage complet de Supabase. Les fichiers fichés dans l'ancienne base mais absents de l'ancien stockage sont listés à part (`absents.tsv`), sans bloquer.
- **Restauration** : identifiant de sauvegarde obligatoire ; l'état présent est sauvegardé puis mis de côté (pas effacé) et remis en place si la restauration échoue.
- **Sauvegardes** : chiffrées (restic), chaque nuit à 2 h, sur la machine et hors de la machine ; 30 jours, puis une par mois pendant 5 ans. Une base dont les données ont fondu de moitié depuis la veille n'est pas sauvegardée (alerte) : une base vidée par erreur ne remplace pas la bonne. Les sauvegardes « avant-… » ne dépendent pas du dépôt distant. Sauvegarde, copie et restauration ne se croisent jamais (verrou). Contrôle à 7 h : alerte par mail si la sauvegarde manque, si le disque dépasse 85 %, ou si la relecture d'un échantillon échoue (le dimanche). Le mot de passe restic doit être recopié dans le coffre du client : sans lui, aucune sauvegarde ne se relit.
- **Tâches planifiées** : seule la mise à jour mensuelle des taux tourne aujourd'hui contre la vraie base (projet « SIRH-test »). Les exports, les médailles et les conventions (KALI) visent l'ancien projet « SIRH » : les lancer contre la vraie base serait un comportement nouveau. Elles restent commentées dans `crontab.exemple`.

## HTTPS

Le certificat de `DOMAINE` et sa clé se posent dans `config/tls/` (chemins réglables par `TLS_CERTIFICAT` et `TLS_CLE`). Chez MAJI, l'administrateur les a déposés dans `/root/martine-tls/` :

```sh
sudo install -d -o "$USER" -m 700 /srv/martine/config/tls
sudo install -o "$USER" -m 644 /root/martine-tls/fullchain.pem /srv/martine/config/tls/certificat.pem
sudo install -o "$USER" -m 600 /root/martine-tls/key.pem       /srv/martine/config/tls/cle.pem
```

À chaque lancement, les scripts vérifient que le certificat couvre `DOMAINE` et va avec sa clé, et alertent 30 jours avant son expiration. Pour le renouveler : remplacer les deux fichiers, puis `O/renouveler-certificat.sh` (vérifie le nouveau certificat, refait `confiance.pem`, redémarre l'aiguilleur et l'API, contrôle). Le contrôle de 7 h alerte chaque jour dans les 30 jours qui précèdent l'expiration. La clé n'entre pas dans les sauvegardes (l'administrateur garde l'original).

Les liens de téléchargement (bulletins, documents) sont fabriqués par la librairie Supabase à partir de `SUPABASE_URL`, qui vaut `https://DOMAINE` : le navigateur les ouvre donc par l'adresse de Martine. L'API appelle Supabase par cette même adresse sans sortir de la machine : dans le réseau Docker, `DOMAINE` est un alias de l'aiguilleur. Pour qu'elle accepte un certificat signé par une autorité interne, elle reçoit `config/tls/confiance.pem` (les autorités publiques de la machine, plus le contenu de `certificat.pem`, qui doit donc contenir l'autorité). Les postes, eux, doivent faire confiance à cette autorité et résoudre `DOMAINE` vers la machine : c'est le client qui les équipe.

Le site ne parle qu'à l'API, jamais à Supabase directement. Les mails (mot de passe oublié compris) partent de l'API par Brevo : le Supabase de la VM n'a pas besoin de serveur de mail, et les inscriptions libres y sont fermées (`DISABLE_SIGNUP=true`). Les comptes sont créés par l'API.

## Ce qui change pour les utilisateurs à la bascule

- Tout le monde se reconnecte une fois (nouvelles clés de session). Les mots de passe restent les mêmes.
- La clé `SECRET_ENCRYPTION_KEY` est absente sur Cloud Run aujourd'hui : `exporter-reglages.sh` en crée une. Si Cloud Run en reçoit une avant la bascule (pour saisir la clé Quadra), c'est elle qui est recopiée, sinon les secrets déjà saisis ne se reliraient plus.

## Sorties réseau dont la machine a besoin

- **Installation et mises en ligne** : `github.com`, `api.github.com`, `raw.githubusercontent.com`, `objects.githubusercontent.com`, `download.docker.com`, Docker Hub (`registry-1.docker.io`, `auth.docker.io`, `production.cloudflare.docker.com`), `public.ecr.aws` (images de la CLI Supabase), `ghcr.io`, `mirror.gcr.io`, `pypi.org`, `files.pythonhosted.org`, `registry.npmjs.org`, `deb.debian.org`, dépôts apt de la distribution.
- **Fonctionnement** : `smtp-relay.brevo.com:587` ; `openrouter.ai` (lecture des pointages, copilote) ; `api.anthropic.com` (relecture IA des bulletins) ; `net-entreprises.fr` (DSN) ; `api.piste.gouv.fr` et `oauth.piste.gouv.fr` (Légifrance) ; `recherche-entreprises.api.gouv.fr` ; `www.urssaf.fr`, `boss.gouv.fr`, `www.legifrance.gouv.fr` (mise à jour des taux).
- **Pendant la copie seulement** : `*.supabase.co` et `*.pooler.supabase.com` (ports 443, 5432 et 6543).
- **Sauvegardes distantes** : `storage.googleapis.com` et `oauth2.googleapis.com` (si dépôt Google Cloud Storage).

## Ce qui reste à décider ailleurs

Ces points sont tranchés par le client, pas par ces fichiers :

- l'accès au site (chez MAJI : par le VPN, pour tout le monde) ;
- le nom et son certificat (chez MAJI : `martine.maji.fr`, autorité interne MAJI) ;
- le dépôt distant des sauvegardes et son accord écrit ;
- l'ouverture des sorties réseau ci-dessus.
