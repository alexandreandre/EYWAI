import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { test as base, expect, type Page, type Request } from '@playwright/test';
import { etatAuth } from './env';

/**
 * Garde des écritures des specs « connecté ».
 *
 * 1. Le site de test porte la vraie paie de clients : aucune écriture n'y part,
 *    sauf dans une société de test créée et vérifiée par le test lui-même
 *    (helpers/societeDeTest.ts). Toute requête d'écriture (POST, PUT, PATCH,
 *    DELETE) vers l'API que le test n'a ni simulée (`page.route` +
 *    `route.fulfill`) ni envoyée dans sa société de test est BLOQUÉE avant de
 *    partir, puis fait échouer le test. Dans la société de test, seules partent
 *    les écritures que le fichier déclare jouer (e2e/ecritures.json), avec
 *    l'en-tête de cette société et aucun autre `company_id` dans le corps.
 *
 * 2. Une écriture simulée n'a jamais touché la base. Le 03/12, « Modifier
 *    l'avance » a cassé au premier clic d'Elsa : le test de bout en bout
 *    simulait l'enregistrement, et un déclencheur de la base échouait. Depuis,
 *    chaque écriture simulée doit avoir sa jumelle jouée pour de vrai dans une
 *    société de test, déclarée dans e2e/ecritures.json (« jouees_pour_de_vrai »).
 *    Une écriture simulée sans jumelle fait échouer le test, sauf la dette
 *    connue du 03/12 (« simulees_sans_jumelle_connues », par fichier), qui ne
 *    doit que diminuer. Un fichier qui déclare des écritures jouées pour de vrai
 *    doit les jouer toutes, avec une réponse sans erreur du serveur (un fichier
 *    d'écritures réelles = un test).
 *
 * Les routes d'un test sont évaluées avant la garde (la dernière enregistrée
 * passe en premier) : une simulation qui répond n'atteint jamais la garde ; une
 * simulation qui appelle `route.fallback()` pour une écriture, si.
 *
 * Exceptions, qui ne touchent à aucune donnée métier : la session (/api/auth/)
 * et le journal d'erreurs d'écran (/api/client-errors).
 */
const LECTURES = new Set(['GET', 'HEAD', 'OPTIONS']);

export function ecritureTolerable(chemin: string): boolean {
  return chemin.startsWith('/api/auth/') || chemin.startsWith('/api/client-errors');
}

/** « PATCH /api/saisies-avances/salary-advances/{id} » : identifiants et dates effacés, sans requête. */
export function ecritureNormalisee(methode: string, url: string): string {
  const { pathname } = new URL(url, 'https://x');
  const chemin = pathname
    .replace(/\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?=\/|$)/gi, '/{id}')
    .replace(/\/\d{4}-\d{2}-\d{2}(?=\/|$)/g, '/{date}')
    .replace(/\/\d{4}-\d{2}(?=\/|$)/g, '/{mois}')
    .replace(/\/\d+(?=\/|$)/g, '/{n}')
    .replace(/\/+$/, '');
  return `${methode.toUpperCase()} ${chemin}`;
}

type Registre = {
  /** Écriture normalisée -> fichier(s) qui la jouent pour de vrai. */
  jouees_pour_de_vrai: Record<string, string | string[]>;
  simulees_sans_jumelle_connues: Record<string, string[]>;
};

const fichiersDe = (valeur: string | string[]): string[] => (Array.isArray(valeur) ? valeur : [valeur]);

const ICI = path.dirname(fileURLToPath(import.meta.url));
const REGISTRE_CHEMIN = path.resolve(ICI, '..', 'ecritures.json');
const DOSSIER_SPECS = path.resolve(ICI, '..', 'connecte');

/** Le registre, et chaque fichier qu'il cite comme jumelle existe (sinon la jumelle serait un fantôme). */
export function lireRegistre(): Registre {
  const registre = JSON.parse(fs.readFileSync(REGISTRE_CHEMIN, 'utf8')) as Registre;
  const fantomes = [...new Set(Object.values(registre.jouees_pour_de_vrai).flatMap(fichiersDe))].filter(
    (f) => !fs.existsSync(path.join(DOSSIER_SPECS, f)),
  );
  if (fantomes.length) {
    throw new Error(`e2e/ecritures.json cite des jumelles introuvables dans e2e/connecte : ${fantomes.join(', ')}`);
  }
  return registre;
}

/** Les écritures que ce fichier déclare jouer pour de vrai. */
function declareesPar(fichier: string): Set<string> {
  return new Set(
    Object.entries(lireRegistre().jouees_pour_de_vrai)
      .filter(([, f]) => fichiersDe(f).includes(fichier))
      .map(([e]) => e),
  );
}

/** Tous les `company_id` / `companyId` d'un corps JSON, à toute profondeur. */
function societesDuCorps(valeur: unknown, trouvees: string[] = []): string[] {
  if (Array.isArray(valeur)) valeur.forEach((v) => societesDuCorps(v, trouvees));
  else if (valeur && typeof valeur === 'object') {
    for (const [cle, v] of Object.entries(valeur)) {
      if ((cle === 'company_id' || cle === 'companyId') && typeof v === 'string') trouvees.push(v);
      else societesDuCorps(v, trouvees);
    }
  }
  return trouvees;
}

/** Ce que la garde sait des écritures d'une page, pendant un test. */
type Etat = {
  fichier: string;
  vues: Request[];
  bloquees: Set<Request>;
  reelles: Set<Request>;
  /** Écritures réelles réussies envoyées hors de la page (API du test, helpers/societeDeTest.ts). */
  reellesParApi: string[];
  /** Société de test vérifiée où les écritures de la page peuvent partir. */
  societe: string | null;
};
const ETATS = new WeakMap<Page, Etat>();

function etatDe(page: Page): Etat {
  const etat = ETATS.get(page);
  if (!etat) throw new Error('Garde des écritures absente : importer `test` depuis helpers/garde.');
  return etat;
}

/**
 * Refuse une écriture réelle que le fichier ne déclare pas, ou qui vise une
 * autre société que la société de test. À appeler avant chaque envoi.
 */
export function exigerEcritureDeclaree(page: Page, methode: string, url: string, corps?: unknown): void {
  const etat = etatDe(page);
  const ecriture = ecritureNormalisee(methode, url);
  if (!declareesPar(etat.fichier).has(ecriture)) {
    throw new Error(`Écriture réelle non déclarée par ${etat.fichier} dans e2e/ecritures.json : ${ecriture}`);
  }
  const etrangeres = societesDuCorps(corps).filter((s) => s !== etat.societe);
  if (etrangeres.length) {
    throw new Error(`Écriture réelle ${ecriture} : company_id d'une autre société dans le corps (${etrangeres.join(', ')})`);
  }
}

/**
 * Laisse partir les écritures de la page qui visent la société de test
 * vérifiée (en-tête X-Active-Company), déclarées par le fichier, sans autre
 * société dans le corps ; toutes les autres retombent sur la garde (bloquées).
 * À n'appeler que par helpers/societeDeTest.ts, après la vérification.
 */
export async function laisserEcrireDans(page: Page, companyId: string): Promise<void> {
  const etat = etatDe(page);
  etat.societe = companyId;
  await page.route(/\/api\//, async (route) => {
    const requete = route.request();
    if (
      LECTURES.has(requete.method()) ||
      !etat.societe ||
      (await requete.headerValue('x-active-company')) !== etat.societe
    ) {
      return route.fallback();
    }
    let corps: unknown;
    try {
      corps = requete.postDataJSON();
    } catch {
      corps = undefined; // multipart ou texte : pas de JSON à lire
    }
    try {
      exigerEcritureDeclaree(page, requete.method(), requete.url(), corps);
    } catch (refus) {
      console.log(`[garde] ${(refus as Error).message}`);
      return route.fallback();
    }
    etat.reelles.add(requete);
    return route.continue();
  });
}

/** Retire le droit d'écrire de la page (la société de test va être supprimée). */
export function plusDEcritureDans(page: Page): void {
  etatDe(page).societe = null;
}

/** Note une écriture réelle réussie, envoyée par l'API du test dans la société de test. */
export function noterEcritureReelle(page: Page, methode: string, url: string): void {
  etatDe(page).reellesParApi.push(ecritureNormalisee(methode, url));
}

/** Les écritures jouées pour de vrai avec succès jusqu'ici, normalisées et sans doublon. */
export async function ecrituresReelles(page: Page): Promise<string[]> {
  const etat = etatDe(page);
  const depuisLEcran: string[] = [];
  for (const requete of etat.reelles) {
    const reponse = await requete.response().catch(() => null);
    if (reponse && reponse.status() < 400) depuisLEcran.push(ecritureNormalisee(requete.method(), requete.url()));
  }
  return [...new Set([...etat.reellesParApi, ...depuisLEcran])].sort();
}

/**
 * Dépôt public, journaux GitHub lisibles par tous : un échec n'y garde que sa
 * première ligne, sans le localisateur, et l'endroit du test, jamais le texte de
 * l'écran. Le détail s'obtient en rejouant le fichier en local.
 */
function sansDonnees(texte: string): string {
  return `${texte.split('\n')[0].split(/ ?(?:getBy\w+|locator)\(/)[0]} (détail masqué : rejouer en local)`;
}

export const test = base.extend<{ gardeEcritures: string[]; journalSansDonnees: void }>({
  // La session de l'ouvrier ; un fichier qui pose la sienne (test.use) la garde.
  // `fournir` plutôt que `use` : la règle des hooks React le prendrait pour un hook.
  storageState: async ({ storageState }, fournir, testInfo) => {
    await fournir(typeof storageState === 'string' ? etatAuth(testInfo.parallelIndex) : storageState);
  },
  journalSansDonnees: [
    // eslint-disable-next-line no-empty-pattern -- Playwright exige la forme ({}, use, testInfo)
    async ({}, use, testInfo) => {
      await use();
      if (!process.env.PLAYWRIGHT_NO_MEDIA) return;
      for (const erreur of testInfo.errors) {
        const message = erreur.message ?? erreur.value ?? '';
        const pile = (erreur.stack ?? '').split('\n').filter((l) => /^\s+at /.test(l));
        erreur.message = sansDonnees(message);
        erreur.stack = [erreur.message, ...pile].join('\n');
        delete erreur.cause;
      }
    },
    { auto: true },
  ],
  gardeEcritures: [
    async ({ page }, use, testInfo) => {
      const fichier = path.basename(testInfo.file);
      const registre = lireRegistre();
      const etat: Etat = {
        fichier,
        vues: [],
        bloquees: new Set(),
        reelles: new Set(),
        reellesParApi: [],
        societe: null,
      };
      ETATS.set(page, etat);
      const bloquees: string[] = [];
      page.on('request', (requete) => {
        if (LECTURES.has(requete.method())) return;
        const { pathname } = new URL(requete.url());
        if (pathname.startsWith('/api/') && !ecritureTolerable(pathname)) etat.vues.push(requete);
      });
      await page.route(/\/api\//, async (route) => {
        const requete = route.request();
        const { pathname } = new URL(requete.url());
        if (LECTURES.has(requete.method()) || ecritureTolerable(pathname)) {
          return route.fallback();
        }
        etat.bloquees.add(requete);
        bloquees.push(`${requete.method()} ${pathname}`);
        await route.abort('blockedbyclient');
      });
      await use(bloquees);
      await reporterLaSession(page, etatAuth(testInfo.parallelIndex));
      expect(bloquees, `écritures non simulées, bloquées par la garde : ${bloquees.join(', ')}`).toEqual([]);

      // Écritures simulées : vues, ni bloquées, ni parties dans la société de test.
      const dette = new Set(registre.simulees_sans_jumelle_connues[fichier] ?? []);
      const simulees = [
        ...new Set(
          etat.vues
            .filter((r) => !etat.bloquees.has(r) && !etat.reelles.has(r))
            .map((r) => ecritureNormalisee(r.method(), r.url())),
        ),
      ].sort();
      const sansJumelle = simulees.filter((e) => !(e in registre.jouees_pour_de_vrai) && !dette.has(e));
      // Inventaire (E2E_INVENTAIRE_ECRITURES=<fichier>) : toutes les écritures
      // simulées sont notées, une ligne JSON par test, pour dresser la dette.
      // La règle des jumelles est alors suspendue, et le test le dit.
      const inventaire = process.env.E2E_INVENTAIRE_ECRITURES;
      if (inventaire) {
        console.warn('[garde] inventaire des écritures : règle des jumelles suspendue pour ce run');
        fs.appendFileSync(inventaire, JSON.stringify({ fichier, test: testInfo.title, simulees }) + '\n');
      } else {
        expect(
          sansJumelle,
          `écritures simulées sans jumelle jouée pour de vrai (${sansJumelle.join(', ')}) : les jouer dans une ` +
            'société de test (helpers/societeDeTest.ts) et les inscrire dans e2e/ecritures.json',
        ).toEqual([]);
      }

      // Un fichier qui déclare des écritures jouées pour de vrai les joue toutes, avec succès.
      if (testInfo.status === 'passed') {
        const jouees = new Set(await ecrituresReelles(page));
        expect(
          [...declareesPar(fichier)].filter((e) => !jouees.has(e)).sort(),
          `écritures déclarées jouées pour de vrai par ${fichier} dans e2e/ecritures.json, mais pas jouées avec succès`,
        ).toEqual([]);
      }
      ETATS.delete(page);
    },
    { auto: true },
  ],
});

/** La session de l'application (src/lib/authSession.ts). */
const CLES_DE_SESSION = ['authToken', 'refreshToken', 'authExpiresAt'];

/**
 * Le jeton de renouvellement change à chaque usage (rotation) : si un test a
 * renouvelé la session, les suivants, repartis du fichier d'origine, en
 * présenteraient un périmé (401 sur /api/auth/refresh, puis session effacée).
 * On reporte donc la session à jour dans le fichier de l'ouvrier, test après
 * test. Une session effacée n'est jamais reportée.
 *
 * Seule la session passe d'un test à l'autre : ni le cache des lectures (une
 * fiche simulée par un test s'affichait dans le suivant, 12-code-pcs rouge
 * depuis le 27/11), ni la société ni le mois choisis, qui faisaient dépendre un
 * test de celui d'avant.
 */
async function reporterLaSession(page: Page, fichier: string) {
  try {
    if (!page.url().startsWith('http')) return;
    const session = await page.evaluate(
      (cles) => cles.map((name) => ({ name, value: window.localStorage.getItem(name) ?? '' })),
      CLES_DE_SESSION,
    );
    if (!session[0].value || !session[1].value) return;
    const etat = JSON.parse(fs.readFileSync(fichier, 'utf8')) as {
      origins: { localStorage: { name: string; value: string }[] }[];
    };
    for (const origine of etat.origins) {
      origine.localStorage = [
        ...origine.localStorage.filter((entree) => !CLES_DE_SESSION.includes(entree.name)),
        ...session.filter((entree) => entree.value),
      ];
    }
    fs.writeFileSync(fichier, JSON.stringify(etat, null, 2));
  } catch {
    // page fermée ou navigation en cours : on garde le fichier tel quel.
  }
}

export { expect };
