# Martine — consignes pour Claude Code

Point d'entrée pour toute session Claude Code, sur un poste comme dans le cloud
(téléphone, claude.ai/code). Le détail vit ailleurs :
[`ARCHITECTURE.md`](ARCHITECTURE.md), [`.claude/rules/`](.claude/rules/),
[`docs/reference/guide-environnement-test.md`](docs/reference/guide-environnement-test.md),
[`docs/reference/donnees-locales.md`](docs/reference/donnees-locales.md).

## Ce qui est en ligne

- Le **site de paie** tourne sur les services Cloud Run et la base Supabase
  « test ». Il porte la **paie réelle d'un client** depuis septembre 2026 : ce
  n'est pas un bac à sable, même si les noms techniques disent « test ».
- Chaque déploiement porte une étiquette `paie-AAAA-MM-JJ.N`. La plus récente
  dit ce qui est en ligne :
  `git ls-remote --tags origin 'paie-*' | tail -1`.
- **`main` est ancienne** (novembre 2026) et reste la branche par défaut sur
  GitHub : une session lancée sans choisir de branche démarre dessus. Vérifier la
  branche avant toute lecture de code.

## Circuit de travail

1. Partir de la branche indiquée au démarrage de la session. À défaut, de la
   branche qui porte la dernière étiquette `paie-*`.
2. Créer une branche `feat/<sujet>` ou `fix/<sujet>`. Ne jamais committer sur
   `main` ni sur une branche `deploy/*`.
   Sur le Mac, toujours dans un worktree (voir « Reprendre sur le Mac »).
3. Commits en français, au format des commits récents :
   `type(domaine): phrase en mots d'utilisatrice`
   (ex. `fix(conges): le congé de naissance n'acquiert pas de congés payés`).
4. Tout changement visible pour les utilisatrices s'inscrit dans
   [`CHANGELOG.md`](CHANGELOG.md), sous « Pas encore déployé », en mots
   d'utilisatrice.
5. Pousser : la CI tourne sur chaque push.
6. Le déploiement (`gh workflow run deploy-test-env.yml --ref <branche>`) est
   décidé par Alexandre. Il refuse un commit sans CI verte et passe par
   l'environnement GitHub `paie-reelle`.

**Un agent ne déclenche jamais** une migration, une resynchro
(`refresh-test-from-prod`), ni un autre workflow qui écrit dans une base.

## Qui merge, qui déploie

Règle d'Alexandre (17/12/2026), pour ses sessions. On met en ligne dès que c'est
prêt.

**L'agent merge seul** dans la branche de travail quand la CI est verte, sauf
pour les cas ci-dessous.

**Il faut l'OK d'Alexandre dans la conversation** pour :

- un calcul de paie, un bulletin, la DSN, un virement, un export comptable ;
- la base (`supabase/**`) et les droits d'accès ;
- les e-mails envoyés, `.github/**`, `.claude/**`, les secrets et ce fichier.

**Déploiement** : même règle. Il met en ligne **toute** la branche depuis la
dernière étiquette `paie-*` : relire cette liste avant, et demander l'OK si elle
contient un des cas ci-dessus qui n'a pas encore été approuvé. Dire en une phrase
ce qui change pour les utilisatrices et comment revenir en arrière. Si GitHub
refuse de lancer le workflow, donner à Alexandre le lien et le nom de la branche.

**Une correction de paie n'est close** que lorsqu'Elsa ou l'expert-comptable l'a
confirmée sur le site.

## Vérifier avant de pousser (= CI bloquante)

Backend, depuis `backend/` avec `backend/.venv`, avec les valeurs factices de
la CI (jamais de vrais secrets) :

```bash
export SUPABASE_URL=https://ci-fake.supabase.co SUPABASE_KEY=ci-fake-anon-key \
  SUPABASE_SERVICE_KEY= OPENROUTER_API_KEY=sk-or-ci-fake
.venv/bin/python -c "from app.main import app"
.venv/bin/python -m pytest tests/unit -q -p no:cacheprovider \
  --disable-socket --allow-unix-socket --timeout=60
```

Compter 4 minutes environ pour les tests unitaires. Pendant l'itération, lancer
d'abord les fichiers de tests du domaine touché, puis la suite complète avant de
pousser.

Frontend, depuis `frontend/` :

```bash
npm run lint && npm run typecheck && npm run test && npm run build
```

Ne jamais lancer `tests/integration` : ces tests écrivent dans la base qui porte
la paie réelle.

**Moteur de paie** : toute modification d'un calcul s'accompagne d'un test
unitaire chiffré (montants attendus au centime). Les tests font la relecture,
pas l'écran d'un téléphone.

## Données et confidentialité (dépôt public)

- **Aucun nom de salarié réel** dans le code, les tests, les fixtures, les
  commits ou les PR. Utiliser un matricule ou un pseudonyme. Si un nom réel
  apparaît dans une demande, ne pas le recopier.
- Les données réelles vivent sous `data/`, gitignoré (règles :
  [`.claude/rules/donnees-locales.mdc`](.claude/rules/donnees-locales.mdc)).
  Une fixture de test est toujours anonymisée.

## Session cloud (téléphone)

- Les dépendances s'installent au démarrage
  ([`scripts/claude-cloud-setup.sh`](scripts/claude-cloud-setup.sh)). En cas
  d'échec signalé, le dire dans la PR.
- **Vrais bulletins et DSN** : `data/` est absent du clone. Si la conversation a
  le connecteur Google Drive, y prendre seulement les fichiers utiles au contrôle
  et les ranger sous `data/` selon
  [`docs/reference/donnees-locales.md`](docs/reference/donnees-locales.md). Ce
  dossier est gitignoré : vérifier `git status` avant chaque commit. Ne citer que
  des matricules et des écarts, jamais un nom.
- **Ni secrets, ni base, ni MCP Supabase**. Le contrôle des noms
  réels (`scripts/verifier_noms_salaries.py`) ne fonctionne pas non plus : sa
  liste est hors git. La règle ci-dessus est donc la seule protection.
- Les backtests (`backtest-paie*`) demandent les fichiers du Drive, et souvent la
  base : faire en cloud ce qui ne demande que les fichiers, et dire ce qui manque.
- Hors de portée en cloud : `/debug-prod`, `fix-supabase`, `questions-elsa`,
  `qa-session`, et toute vérification sur la base.
- **Alexandre valide depuis un téléphone, pas en lisant du code.** Pour tout
  écran modifié : `node scripts/captures-telephone.mjs /login` (les pages
  touchées), puis montrer les images dans la conversation. Jamais de capture qui
  montre un vrai salarié.
- Finir par une PR vers la branche de départ, qui dit ce qui a été vérifié et
  ce qui reste à vérifier sur le site.

## Reprendre sur le Mac

Le dossier `~/dev/EYWAI` est partagé par plusieurs sessions en même temps : **ne
jamais y changer de branche** (ni `git checkout`, ni `git switch`). Reprendre une
branche dans un worktree à elle :

```bash
git fetch origin <branche>
git worktree add .claude/worktrees/<sujet> -b <branche> origin/<branche>
```

`claude --teleport` récupère aussi la conversation d'une session cloud : le lancer
depuis ce worktree, jamais depuis `~/dev/EYWAI`, car il peut changer de branche.
Jamais de `git stash` sans nom, jamais de `push --force`.
