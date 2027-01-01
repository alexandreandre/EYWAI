# Stratégie QA EYWAI

Date : 2026-08-11 · Monté et passé en revue adversariale le même jour.

## Les trois étages

| Étage | Quoi | Quand | Où |
|---|---|---|---|
| 1. QA exploratoire IA | Claude + Playwright MCP explore l'app en utilisateur, relève bugs/console/réseau/UX | à la demande : `/qa-session` | env de **test** |
| 2. E2E Playwright | Suite de non-régression sur les parcours critiques | local (`npm run e2e`), après chaque déploiement du test, et à la demande | env de **test** |
| 3. Smoke prod | GET anonymes : front servi, bundle JS chargeable, `/health` backend | toutes les heures, automatique | prod (lecture seule) |

Ce qui a été **écarté, et pourquoi** : Momentic / QA Wolf / BrowserStack
(3-4 abonnements prématurés pour un produit mono-dev) ; Meticulous
(enregistre les parcours de vrais utilisateurs → données de paie réelles
chez un tiers, exclu RGPD) ; Checkly (le smoke maison gratuit suffit à ce
stade — à reconsidérer si besoin de scénarios connectés multi-régions).

## Règles de sécurité (non négociables)

- **Jamais contre la prod** : garde en **allowlist** dans
  `frontend/e2e/helpers/env.ts` — seuls les hôtes de l'env de test,
  `localhost` et `127.0.0.1` sont acceptés pour `E2E_BASE_URL` et
  `E2E_API_URL`. Le seul contact avec la prod est le smoke anonyme en lecture.
- **Aucun artefact CI** : dépôt public ⇒ les artefacts GitHub Actions sont
  téléchargeables par n'importe qui. Le workflow E2E n'uploade donc RIEN
  (pas de rapport, ni screenshots, ni vidéos, ni traces — elles contiennent
  les réponses API avec données réelles et les jetons du compte QA). En CI,
  `PLAYWRIGHT_NO_MEDIA=1` coupe toute capture ; en cas d'échec, rejouer en
  local pour diagnostiquer.
- **Jamais le bouton « Resynchroniser depuis la prod »** (bandeau orange).
  Playwright rejette les `confirm()` par défaut, et aucune spec ne le vise.
- Aucun identifiant dans le dépôt : `.env.e2e` est gitignoré, la CI passe
  par les secrets GitHub. Les constats QA (nominatifs) vont dans
  `data/qa/constats/`, gitignoré — jamais dans `docs/`.
- Suite en `workers: 2`, jamais plus : l'env de test est partagé (Elsa peut y
  être) et sa base est petite. Jamais deux suites complètes en même temps
  (locale et GitHub) : leur charge cumulée donne de faux rouges.
- **Journaux publics** : avec `PLAYWRIGHT_NO_MEDIA=1`, une erreur est réduite à
  sa première ligne, jamais le texte lu à l'écran, et aucun test n'écrit une
  valeur de paie dans le journal. Le détail s'obtient en rejouant en local.
- Les specs v1 sont en **lecture seule** (navigation, onglets, fiches). Les
  scénarios d'écriture (créer une absence, générer un bulletin) viendront en
  v2, avec nettoyage après test.

## Écritures jouées pour de vrai (depuis le 03/12/2026)

Le 03/12, « Modifier l'avance » a échoué au premier clic d'Elsa (42703,
`record "new" has no field "updated_at"`) : la table des versements portait
depuis l'origine un déclencheur qui écrit une colonne absente. Les tests
unitaires tournent sur une fausse base, et le test de bout en bout simulait
l'enregistrement : l'écriture n'avait jamais touché une vraie base. Trois
gardes depuis :

1. **Contrôle du schéma, à chaque déploiement du test (bloquant)** —
   `supabase/controles/controle_declencheurs.sql`, job « Contrôle du schéma »
   de `deploy-test-env.yml`, après la migration. Il lit chaque fonction de
   déclencheur (NEW.x / OLD.x contre les colonnes de la table) et exécute
   chaque déclencheur de modification sur une ligne de sa table, essai annulé :
   rien n'est écrit. Il est aussi joué dans la transaction de chaque migration :
   un déclencheur fautif l'annule en entier. Le contrôle lui-même est essayé en
   CI sur un Postgres jetable (`essai_controle_declencheurs.sh`, job « Contrôle
   du schéma »).
1 bis. **Colonnes réelles dans les tests unitaires** — la base en mémoire
   (`backend/tests/unit/base_en_memoire.py`) refuse toute écriture d'une colonne
   absente de `backend/tests/fixtures/schema_colonnes.json` (rafraîchi par
   `backend/scripts/rafraichir_schema_colonnes.py`) ; le déploiement refuse un
   fichier qui annonce une colonne absente de la base
   (`supabase/controles/controle_colonnes.sql`).
2. **Écritures réelles dans une société de test** — fixture `societeDeTest`
   de `helpers/societeDeTest.ts` : le test reçoit une société de test « QA e2e »
   créée et vérifiée (marquée de test, société active pour le serveur), y écrit
   pour de vrai (API et écran), et la fixture la réinitialise puis la supprime
   après le test, même en cas d'échec. La garde (`helpers/garde.ts`) ne laisse
   partir que les écritures déclarées par le fichier, avec l'en-tête de cette
   société et sans autre `company_id` dans le corps ; toutes les autres restent
   bloquées. Une écriture ne compte jouée que si le serveur l'a acceptée.
   Premier parcours : `46-ecritures-reelles-avances.spec.ts`.
3. **Pas de simulation sans jumelle réelle** — `frontend/e2e/ecritures.json`.
   Chaque écriture simulée par un test doit être jouée pour de vrai par un autre
   (`jouees_pour_de_vrai` : écriture → fichier(s), qui doivent exister), sinon
   le test échoue. Dette dressée le 03/12 par un passage complet en mode
   inventaire (`E2E_INVENTAIRE_ECRITURES=<fichier>`) : 27 écritures dans 19
   fichiers. La dette du 03/12
   (`simulees_sans_jumelle_connues`, par fichier) ne fait que diminuer : on n'y
   ajoute rien. Un fichier qui déclare des écritures réelles doit les jouer toutes.

Règle de travail : un lot qui écrit d'une façon nouvelle (nouvelle route,
nouvel UPDATE, nouvelle colonne) n'est prêt qu'une fois son écriture jouée pour
de vrai dans une société de test, après le déploiement et avant tout message à
Elsa. Ce qui n'a pas été joué se dit en tête du compte rendu.

## Fichiers

- `frontend/e2e/helpers/env.ts` — URLs, allowlist anti-prod, lecture `.env.e2e`
- `frontend/e2e/helpers/erreurs.ts` — collecte console/5xx/réseau + `verifierPageSaine`
- `frontend/playwright.config.ts` — projets public/setup/connecte, médias coupés en CI
- `frontend/e2e/public/` — dispo + login (sans compte)
- `frontend/e2e/connecte/` — bandeau test, navigation 15 pages, collaborateurs, paie, exports
- `frontend/e2e/auth.setup.ts` — une connexion par ouvrier, session réutilisée (le jeton de renouvellement ne sert qu'une fois : deux ouvriers ne peuvent pas partager la même)
- `scripts/qa/seed_qa_user.sql` — création du compte QA (mot de passe via `set_config('qa.pw', …)`)
- `.github/workflows/qa-e2e-test-env.yml` — E2E : après Deploy test env + manuel
- `.github/workflows/qa-smoke-prod.yml` — smoke prod horaire
- `.claude/skills/qa-session/SKILL.md` — protocole d'exploration (`/qa-session`)
- `data/qa/constats/` — rapports des sessions exploratoires (gitignoré)

## Compte QA

`qa.playwright@eywai.access.local`, rôle `super_admin` (même modèle que le
compte plateforme existant : aucune ligne `user_company_accesses` requise),
uniquement sur l'env de test. Mot de passe **alphanumérique** (il transite
par un `-c` shell dans la resynchro) : `frontend/.env.e2e` en local, secrets
GitHub `QA_E2E_EMAIL` / `QA_E2E_PASSWORD` en CI.

La resynchro test←prod efface ce compte, et le workflow
`refresh-test-from-prod.yml` **le recrée automatiquement** (dernière étape,
via `psql` + `scripts/qa/seed_qa_user.sql`). Création manuelle : SQL Editor
du projet de test, `select set_config('qa.pw', '<mdp>', false);` suivi du
contenu du script dans la même exécution.

## Mise en service — faite le 2026-08-12

Compte QA créé sur l'env de test (auth.users + profiles + **super_admins** —
sans la ligne `super_admins`, le compte tombe dans l'Espace Collaborateur),
secrets GitHub `QA_E2E_EMAIL`/`QA_E2E_PASSWORD` posés, suite complète verte
(25 tests). Premiers constats applicatifs : `data/qa/constats/2026-08-12.md`.

## Lancer

```bash
cd frontend
npm run e2e            # toute la suite (env de test distant)
npm run e2e -- --project=public   # sans compte QA
npm run e2e:ui         # mode interactif
npm run e2e:report     # dernier rapport HTML (local uniquement)
npm run e2e:typecheck  # vérification TypeScript des specs
```

## Durée de la suite (01/01/2027)

Le job GitHub est coupé à 30 minutes. Une suite coupée finit « annulée » : ni
verte ni rouge, et les derniers fichiers (les écritures réelles) ne sont jamais
joués. C'était le cas de presque tous les passages depuis le 07/12. Ce qui
l'évite, dans `frontend/playwright.config.ts` :

- deux ouvriers et une seule reprise (un test cassé coûtait trois fois son délai) ;
- arrêt par Playwright lui-même à 25 minutes, ou au 15ᵉ échec : le résultat est
  alors **rouge**, avec la liste des échecs et le nombre de tests non joués ;
- connexion impossible : les tests connectés ne partent pas, rouge en une
  minute environ.

Un test qui dépend d'une donnée du moment (un brouillon marqué tel jour, une
prime à saisir, la semaine affichée par défaut) casse tout seul quelques
semaines plus tard : simuler cette donnée dans la réponse lue, ou choisir la
semaine explicitement.

`workflow_run` joue le fichier de workflow de **`main`**, avec les specs et la
config du commit déployé. Un réglage utile dès le prochain déploiement va donc
dans `playwright.config.ts` ou `e2e/helpers/env.ts` (ex. `E2E_MODE_PAIE`, `off`
par défaut comme le site), pas dans le `.yml`.

## Maintenance et évolutions prévues

1. **v2 écriture** : scénarios créer/annuler une absence, générer puis
   supprimer un bulletin sur un salarié dédié QA, avec nettoyage.
2. **Compte collaborateur** : dupliquer le seed avec rôle `salarie` pour
   tester l'espace collaborateur.
3. **`data-testid`** : en ajouter progressivement sur les éléments ciblés par
   les tests (le code n'en a aucun aujourd'hui — sélecteurs par rôle/texte).
4. Chaque bug corrigé (session `/qa-session` ou terrain) gagne sa spec de
   non-régression dans `frontend/e2e/`.

## Constats déjà relevés (2026-08-11)

- Le bandeau « ENVIRONNEMENT DE TEST » n'apparaît **pas sur la page de
  login** : rien n'y distingue le test de la prod, alors que le guide promet
  le bandeau « en haut de chaque page ». Suggestion : monter `TestEnvBanner`
  aussi sur les pages publiques (`/login`, `/forgot-password`).
