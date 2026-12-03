import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { test as base, expect, type Page, type Request } from '@playwright/test';
import { ETAT_AUTH } from './env';

/**
 * Garde des écritures des specs « connecté ».
 *
 * 1. Le site de test porte la vraie paie de clients : aucune écriture n'y part,
 *    sauf dans une société de test créée et vérifiée par le test lui-même
 *    (helpers/societeDeTest.ts). Toute requête d'écriture (POST, PUT, PATCH,
 *    DELETE) vers l'API que le test n'a ni simulée (`page.route` +
 *    `route.fulfill`) ni envoyée dans sa société de test est BLOQUÉE avant de
 *    partir, puis fait échouer le test.
 *
 * 2. Une écriture simulée n'a jamais touché la base. Le 03/12, « Modifier
 *    l'avance » a cassé au premier clic d'Elsa : le test de bout en bout
 *    simulait l'enregistrement, et un déclencheur de la base échouait. Depuis,
 *    chaque écriture simulée doit avoir sa jumelle jouée pour de vrai dans une
 *    société de test, déclarée dans e2e/ecritures.json (« jouees_pour_de_vrai »).
 *    Une écriture simulée sans jumelle fait échouer le test, sauf la dette
 *    connue du 03/12 (« simulees_sans_jumelle_connues », par fichier), qui ne
 *    doit que diminuer. Un fichier qui déclare des écritures jouées pour de vrai
 *    doit les jouer toutes (un fichier d'écritures réelles = un test).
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

/** « PATCH /api/saisies-avances/salary-advances/{id} » : identifiants effacés, sans requête. */
export function ecritureNormalisee(methode: string, url: string): string {
  const { pathname } = new URL(url, 'https://x');
  const chemin = pathname
    .replace(/\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?=\/|$)/gi, '/{id}')
    .replace(/\/\d+(?=\/|$)/g, '/{n}');
  return `${methode.toUpperCase()} ${chemin}`;
}

type Registre = {
  jouees_pour_de_vrai: Record<string, string>;
  simulees_sans_jumelle_connues: Record<string, string[]>;
};

const REGISTRE_CHEMIN = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', 'ecritures.json');

export function lireRegistre(): Registre {
  return JSON.parse(fs.readFileSync(REGISTRE_CHEMIN, 'utf8')) as Registre;
}

/** Ce que la garde sait des écritures d'une page, pendant un test. */
type Etat = {
  vues: Request[];
  bloquees: Set<Request>;
  reelles: Set<Request>;
  /** Écritures réelles envoyées hors de la page (API du test, helpers/societeDeTest.ts). */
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
 * Laisse partir les écritures de la page qui visent la société de test
 * vérifiée (en-tête X-Active-Company), et elles seules. À n'appeler que par
 * helpers/societeDeTest.ts, après la vérification de la société.
 */
export async function laisserEcrireDans(page: Page, companyId: string): Promise<void> {
  const etat = etatDe(page);
  etat.societe = companyId;
  await page.route(/\/api\//, async (route) => {
    const requete = route.request();
    if (
      !LECTURES.has(requete.method()) &&
      etat.societe &&
      (await requete.headerValue('x-active-company')) === etat.societe
    ) {
      etat.reelles.add(requete);
      return route.continue();
    }
    return route.fallback();
  });
}

/** Retire le droit d'écrire de la page (la société de test va être supprimée). */
export function plusDEcritureDans(page: Page): void {
  etatDe(page).societe = null;
}

/** Note une écriture réelle envoyée par l'API du test dans la société de test. */
export function noterEcritureReelle(page: Page, methode: string, url: string): void {
  etatDe(page).reellesParApi.push(ecritureNormalisee(methode, url));
}

/** Les écritures jouées pour de vrai jusqu'ici, normalisées et sans doublon. */
export function ecrituresReelles(page: Page): string[] {
  const etat = etatDe(page);
  const toutes = [...etat.reellesParApi, ...[...etat.reelles].map((r) => ecritureNormalisee(r.method(), r.url()))];
  return [...new Set(toutes)].sort();
}

export const test = base.extend<{ gardeEcritures: string[] }>({
  gardeEcritures: [
    async ({ page }, use, testInfo) => {
      const etat: Etat = { vues: [], bloquees: new Set(), reelles: new Set(), reellesParApi: [], societe: null };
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
      await reporterLaSession(page);
      expect(bloquees, 'écritures non simulées, bloquées par la garde').toEqual([]);

      // Écritures simulées : vues, ni bloquées, ni parties dans la société de test.
      const registre = lireRegistre();
      const fichier = path.basename(testInfo.file);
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
      const inventaire = process.env.E2E_INVENTAIRE_ECRITURES;
      if (inventaire) {
        fs.appendFileSync(inventaire, JSON.stringify({ fichier, test: testInfo.title, simulees }) + '\n');
      }
      if (!inventaire) expect(
        sansJumelle,
        'écritures simulées sans jumelle jouée pour de vrai : les jouer dans une société de test ' +
          '(helpers/societeDeTest.ts) et les inscrire dans e2e/ecritures.json',
      ).toEqual([]);

      // Un fichier qui déclare des écritures jouées pour de vrai les joue toutes.
      if (testInfo.status === 'passed') {
        const declarees = Object.entries(registre.jouees_pour_de_vrai)
          .filter(([, f]) => f === fichier)
          .map(([e]) => e)
          .sort();
        const jouees = new Set(ecrituresReelles(page));
        expect(
          declarees.filter((e) => !jouees.has(e)),
          `écritures déclarées jouées pour de vrai par ${fichier} dans e2e/ecritures.json, mais pas jouées`,
        ).toEqual([]);
      }
      ETATS.delete(page);
    },
    { auto: true },
  ],
});

/**
 * Le jeton de renouvellement change à chaque usage (rotation) : si un test a
 * renouvelé la session, les suivants, repartis du fichier d'origine, en
 * présenteraient un périmé (401 sur /api/auth/refresh, puis session effacée).
 * On reporte donc la session à jour dans le fichier, test après test
 * (workers: 1). Une session effacée n'est jamais reportée.
 */
async function reporterLaSession(page: import('@playwright/test').Page) {
  try {
    if (!page.url().startsWith('http')) return;
    const encoreConnecte = await page.evaluate(
      () => !!window.localStorage.getItem('authToken') && !!window.localStorage.getItem('refreshToken'),
    );
    if (encoreConnecte) await page.context().storageState({ path: ETAT_AUTH });
  } catch {
    // page fermée ou navigation en cours : on garde le fichier tel quel.
  }
}

export { expect };
