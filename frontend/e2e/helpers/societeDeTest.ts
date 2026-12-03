import type { Page } from '@playwright/test';
import { API_URL } from './env';
import {
  expect,
  exigerEcritureDeclaree,
  laisserEcrireDans,
  noterEcritureReelle,
  plusDEcritureDans,
  test as testGarde,
} from './garde';

/**
 * Une société de test où un test joue ses écritures pour de vrai.
 *
 * Le 03/12, « Modifier l'avance » a cassé au premier clic réel : le test de
 * bout en bout simulait l'enregistrement, et rien d'autre n'écrivait dans une
 * vraie base. Ici, l'écriture part au vrai serveur et à la vraie base, dans une
 * société de test créée pour l'occasion, puis réinitialisée et supprimée.
 *
 * Usage : `import { test, expect } from '../helpers/societeDeTest'`, puis la
 * fixture `societeDeTest` dans le test. La fixture crée la société avant le
 * test et la retire après, même en cas d'échec ou de délai dépassé.
 *
 * Garde-fous, avant toute écriture :
 * - la société est créée par le test, son nom porte « QA e2e » et elle est
 *   marquée société de test (visible de son seul créateur, rien n'en part) ;
 *   chaque écriture de l'API revérifie qu'elle l'est toujours ;
 * - le serveur la prend pour société active (GET /api/auth/me avec l'en-tête) ;
 * - seules partent les écritures que le fichier déclare dans
 *   e2e/ecritures.json, avec l'en-tête de cette société et sans autre
 *   `company_id` dans le corps (helpers/garde.ts) ; toutes les autres
 *   restent bloquées.
 * Les restes d'un test interrompu (sociétés « QA e2e » de plus d'une heure)
 * sont retirés au début du suivant ; celles d'un run en cours ailleurs, non.
 */
export const MARQUE_QA = 'QA e2e';

/** Page légère de l'origine de l'application : la session s'y lit sans écran. */
const PAGE_LEGERE = '/robots.txt';
/** Âge à partir duquel une société « QA e2e » est un reste à retirer. */
const AGE_D_UN_RESTE_MS = 60 * 60 * 1000;

export type SocieteDeTest = { id: string; nom: string };
type SocieteDuCompte = { company_id: string; company_name: string | null; societe_de_test?: boolean | null };

const estDuTest = (s: SocieteDuCompte) => s.societe_de_test === true && (s.company_name ?? '').includes(MARQUE_QA);

/** L'heure de création, lue dans le nom (« QA e2e AAAA-MM-JJ HH:MM », UTC). */
function creeeLe(nom: string): number | null {
  const m = nom.match(/QA e2e (\d{4}-\d{2}-\d{2}) (\d{2}:\d{2})/);
  return m ? Date.parse(`${m[1]}T${m[2]}:00Z`) : null;
}

async function jeton(page: Page): Promise<string> {
  if (!page.url().startsWith('http')) await page.goto(PAGE_LEGERE);
  const valeur = await page.evaluate(() => localStorage.getItem('authToken'));
  expect(valeur, 'session du compte QA').toBeTruthy();
  return valeur!;
}

async function societesDuCompte(page: Page): Promise<SocieteDuCompte[]> {
  const r = await page.request.get(`${API_URL}/api/users/my-companies`, {
    headers: { Authorization: `Bearer ${await jeton(page)}` },
  });
  expect(r.ok(), 'GET /api/users/my-companies').toBeTruthy();
  return (await r.json()) as SocieteDuCompte[];
}

/** Avant toute écriture : société de test « QA e2e » du compte, et société active pour le serveur. */
async function verifier(page: Page, societe: SocieteDeTest): Promise<void> {
  const fiche = (await societesDuCompte(page)).find((s) => s.company_id === societe.id);
  expect(fiche, `société ${societe.id} accessible au compte QA`).toBeTruthy();
  expect(estDuTest(fiche!), `« ${fiche!.company_name} » est une société de test « ${MARQUE_QA} »`).toBe(true);
  const moi = await page.request.get(`${API_URL}/api/auth/me`, {
    headers: { Authorization: `Bearer ${await jeton(page)}`, 'X-Active-Company': societe.id },
  });
  expect(moi.ok(), 'GET /api/auth/me').toBeTruthy();
  const { active_company_id } = (await moi.json()) as { active_company_id?: string | null };
  expect(active_company_id, 'le serveur prend la société de test pour société active').toBe(societe.id);
}

type Methode = 'POST' | 'PUT' | 'PATCH' | 'DELETE';
type Corps = { json?: unknown; multipart?: Record<string, string> };

/** Envoie une écriture déclarée ; la note jouée pour de vrai si le serveur l'accepte. */
async function envoyer(
  page: Page,
  methode: Methode,
  url: string,
  entetes: Record<string, string>,
  corps: Corps,
): Promise<import('@playwright/test').APIResponse> {
  exigerEcritureDeclaree(page, methode, url, corps.json);
  const r = await page.request.fetch(url, {
    method: methode,
    headers: entetes,
    ...(corps.json !== undefined ? { data: corps.json } : {}),
    ...(corps.multipart ? { multipart: corps.multipart } : {}),
    failOnStatusCode: false,
  });
  if (r.ok()) noterEcritureReelle(page, methode, url);
  return r;
}

/** Une écriture envoyée par l'API dans la société de test (revérifiée juste avant). */
export async function ecrireDans<T = unknown>(
  page: Page,
  societe: SocieteDeTest,
  methode: Methode,
  chemin: string,
  corps: Corps = {},
): Promise<T> {
  await verifier(page, societe);
  const r = await envoyer(
    page,
    methode,
    `${API_URL}${chemin}`,
    { Authorization: `Bearer ${await jeton(page)}`, 'X-Active-Company': societe.id },
    corps,
  );
  expect(r.ok(), `${methode} ${chemin.split('?')[0]} → ${r.status()} ${r.ok() ? '' : await r.text()}`).toBeTruthy();
  return (r.status() === 204 ? null : await r.json()) as T;
}

/** Lecture de l'API dans la société de test. */
export async function lireDans<T = unknown>(page: Page, societe: SocieteDeTest, chemin: string): Promise<T> {
  const r = await page.request.get(`${API_URL}${chemin}`, {
    headers: { Authorization: `Bearer ${await jeton(page)}`, 'X-Active-Company': societe.id },
  });
  expect(r.ok(), `GET ${chemin.split('?')[0]} → ${r.status()}`).toBeTruthy();
  return (await r.json()) as T;
}

/**
 * Crée la société de test, la vérifie, en fait la société active de l'écran
 * et y autorise les écritures déclarées. Retire d'abord les restes de plus
 * d'une heure. Si un pas échoue après la création, la société est retirée.
 */
async function ouvrirUneSocieteDeTest(page: Page): Promise<SocieteDeTest> {
  await page.goto(PAGE_LEGERE);
  for (const reste of (await societesDuCompte(page)).filter(estDuTest)) {
    const cree = creeeLe(reste.company_name ?? '');
    if (cree !== null && Date.now() - cree < AGE_D_UN_RESTE_MS) continue; // run en cours ailleurs
    await fermerLaSocieteDeTest(page, { id: reste.company_id, nom: reste.company_name ?? '' });
  }
  const horodatage = new Date().toISOString().slice(0, 16).replace('T', ' ');
  const r = await envoyer(
    page,
    'POST',
    `${API_URL}/api/company/societes-de-test`,
    { Authorization: `Bearer ${await jeton(page)}` },
    { json: { nom: `${MARQUE_QA} ${horodatage}` } },
  );
  expect(r.status(), `création de la société de test : ${r.ok() ? '' : await r.text()}`).toBe(201);
  const cree = (await r.json()) as { company_id: string; company_name: string };
  const societe = { id: cree.company_id, nom: cree.company_name };
  try {
    await verifier(page, societe);
    await laisserEcrireDans(page, societe.id);
    await page.evaluate((id) => {
      localStorage.setItem('activeCompanyId', id);
      localStorage.removeItem('martine-rq-cache-v2');
    }, societe.id);
  } catch (erreur) {
    await fermerLaSocieteDeTest(page, societe).catch(() => undefined);
    throw erreur;
  }
  console.log(`[société de test] ${societe.nom} (${societe.id})`);
  return societe;
}

/** Réinitialise puis supprime la société de test « QA e2e » ; vérifie qu'elle a disparu du compte. */
async function fermerLaSocieteDeTest(page: Page, societe: SocieteDeTest): Promise<void> {
  plusDEcritureDans(page);
  if (new URL(page.url().startsWith('http') ? page.url() : 'about:blank').pathname !== PAGE_LEGERE) {
    await page.goto(PAGE_LEGERE);
  }
  const fiche = (await societesDuCompte(page)).find((s) => s.company_id === societe.id);
  if (!fiche) return;
  expect(estDuTest(fiche), `« ${fiche.company_name} » est une société de test « ${MARQUE_QA} »`).toBe(true);
  const nom = fiche.company_name ?? societe.nom;
  const entetes = { Authorization: `Bearer ${await jeton(page)}`, 'X-Active-Company': societe.id };

  const vider = await envoyer(page, 'POST', `${API_URL}/api/dsn-import/societes/${societe.id}/reinitialiser`, entetes, {
    json: { confirmation: nom },
  });
  expect(vider.ok(), `réinitialisation de la société de test : ${vider.ok() ? '' : await vider.text()}`).toBeTruthy();

  const supprimer = await envoyer(
    page,
    'DELETE',
    `${API_URL}/api/company/societes-de-test/${societe.id}?confirmation=${encodeURIComponent(nom)}`,
    entetes,
    {},
  );
  expect(supprimer.ok(), `suppression de la société de test : ${supprimer.ok() ? '' : await supprimer.text()}`).toBeTruthy();

  expect((await societesDuCompte(page)).some((s) => s.company_id === societe.id), 'société de test supprimée').toBe(false);
  await page.evaluate((id) => {
    if (localStorage.getItem('activeCompanyId') === id) localStorage.removeItem('activeCompanyId');
    localStorage.removeItem('martine-rq-cache-v2');
  }, societe.id);
  console.log(`[société de test] supprimée : ${nom}`);
}

/**
 * `test` avec la fixture `societeDeTest` : créée avant le test, retirée après
 * (teardown de fixture, joué même si le test échoue ou dépasse son délai,
 * page encore ouverte), avant le bilan de la garde des écritures.
 */
export const test = testGarde.extend<{ societeDeTest: SocieteDeTest }>({
  // `fournir` plutôt que `use` : la règle des hooks React le prendrait pour un hook.
  societeDeTest: async ({ page }, fournir) => {
    const societe = await ouvrirUneSocieteDeTest(page);
    try {
      await fournir(societe);
    } finally {
      await fermerLaSocieteDeTest(page, societe);
    }
  },
});

export { expect };
