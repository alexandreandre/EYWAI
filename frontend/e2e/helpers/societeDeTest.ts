import { expect, type Page } from '@playwright/test';
import { API_URL } from './env';
import { laisserEcrireDans, noterEcritureReelle, plusDEcritureDans } from './garde';

/**
 * Une société de test où un test joue ses écritures pour de vrai.
 *
 * Le 03/12, « Modifier l'avance » a cassé au premier clic réel : le test de
 * bout en bout simulait l'enregistrement, et rien d'autre n'écrivait dans une
 * vraie base. Ici, l'écriture part au vrai serveur et à la vraie base, dans une
 * société de test créée pour l'occasion, puis réinitialisée et supprimée.
 *
 * Garde-fous, tous vérifiés avant la première écriture :
 * - la société est créée par le test, son nom porte « QA e2e » et elle est
 *   marquée société de test (visible de son seul créateur, rien n'en part) ;
 * - le serveur la prend pour société active (GET /api/auth/me avec l'en-tête) :
 *   un en-tête ignoré ferait écrire dans la première société du compte QA, une
 *   vraie ; chaque écriture de l'API refait cette vérification ;
 * - les écritures de l'écran ne partent qu'avec son en-tête (helpers/garde.ts),
 *   toutes les autres restent bloquées.
 * Les restes d'un test interrompu (sociétés « QA e2e ») sont retirés au début
 * du suivant. Seules les sociétés de test « QA e2e » sont jamais touchées.
 */
export const MARQUE_QA = 'QA e2e';

/** Page légère de l'origine de l'application : la session s'y lit sans écran. */
const PAGE_LEGERE = '/robots.txt';

export type SocieteDeTest = { id: string; nom: string };
type SocieteDuCompte = { company_id: string; company_name: string | null; societe_de_test?: boolean | null };

const estDuTest = (s: SocieteDuCompte) => s.societe_de_test === true && (s.company_name ?? '').includes(MARQUE_QA);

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

/** Avant toute écriture : société de test du test, et société active pour le serveur. */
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

type Corps = { json?: unknown; multipart?: Record<string, string> };

/** Une écriture envoyée par l'API dans la société de test (vérifiée juste avant), notée jouée pour de vrai. */
export async function ecrireDans<T = unknown>(
  page: Page,
  societe: SocieteDeTest,
  methode: 'POST' | 'PUT' | 'PATCH' | 'DELETE',
  chemin: string,
  corps: Corps = {},
): Promise<T> {
  await verifier(page, societe);
  const url = `${API_URL}${chemin}`;
  const r = await page.request.fetch(url, {
    method: methode,
    headers: { Authorization: `Bearer ${await jeton(page)}`, 'X-Active-Company': societe.id },
    ...(corps.json !== undefined ? { data: corps.json } : {}),
    ...(corps.multipart ? { multipart: corps.multipart } : {}),
    failOnStatusCode: false,
  });
  noterEcritureReelle(page, methode, url);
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
 * et y autorise les écritures de la page. Retire d'abord les restes « QA e2e ».
 */
export async function ouvrirUneSocieteDeTest(page: Page): Promise<SocieteDeTest> {
  await page.goto(PAGE_LEGERE);
  for (const reste of (await societesDuCompte(page)).filter(estDuTest)) {
    await fermerLaSocieteDeTest(page, { id: reste.company_id, nom: reste.company_name ?? '' });
  }
  const horodatage = new Date().toISOString().slice(0, 16).replace('T', ' ');
  const url = `${API_URL}/api/company/societes-de-test`;
  const r = await page.request.post(url, {
    headers: { Authorization: `Bearer ${await jeton(page)}` },
    data: { nom: `${MARQUE_QA} ${horodatage}` },
    failOnStatusCode: false,
  });
  noterEcritureReelle(page, 'POST', url);
  expect(r.status(), `création de la société de test : ${r.ok() ? '' : await r.text()}`).toBe(201);
  const cree = (await r.json()) as { company_id: string; company_name: string };
  const societe = { id: cree.company_id, nom: cree.company_name };
  await verifier(page, societe);
  await laisserEcrireDans(page, societe.id);
  await page.evaluate((id) => {
    localStorage.setItem('activeCompanyId', id);
    localStorage.removeItem('martine-rq-cache-v2');
  }, societe.id);
  console.log(`[société de test] ${societe.nom} (${societe.id})`);
  return societe;
}

/** Réinitialise puis supprime la société de test ; vérifie qu'elle a disparu du compte. */
export async function fermerLaSocieteDeTest(page: Page, societe: SocieteDeTest): Promise<void> {
  plusDEcritureDans(page);
  if (new URL(page.url().startsWith('http') ? page.url() : 'about:blank').pathname !== PAGE_LEGERE) {
    await page.goto(PAGE_LEGERE);
  }
  const fiche = (await societesDuCompte(page)).find((s) => s.company_id === societe.id);
  if (!fiche) return;
  expect(estDuTest(fiche), `« ${fiche.company_name} » est une société de test « ${MARQUE_QA} »`).toBe(true);
  const nom = fiche.company_name ?? societe.nom;
  const entetes = { Authorization: `Bearer ${await jeton(page)}`, 'X-Active-Company': societe.id };

  const urlVider = `${API_URL}/api/dsn-import/societes/${societe.id}/reinitialiser`;
  const vider = await page.request.post(urlVider, { headers: entetes, data: { confirmation: nom }, failOnStatusCode: false });
  noterEcritureReelle(page, 'POST', urlVider);
  expect(vider.ok(), `réinitialisation de la société de test : ${vider.ok() ? '' : await vider.text()}`).toBeTruthy();

  const urlSupprimer = `${API_URL}/api/company/societes-de-test/${societe.id}?confirmation=${encodeURIComponent(nom)}`;
  const supprimer = await page.request.delete(urlSupprimer, { headers: entetes, failOnStatusCode: false });
  noterEcritureReelle(page, 'DELETE', urlSupprimer);
  expect(supprimer.ok(), `suppression de la société de test : ${supprimer.ok() ? '' : await supprimer.text()}`).toBeTruthy();

  expect((await societesDuCompte(page)).some((s) => s.company_id === societe.id), 'société de test supprimée').toBe(false);
  await page.evaluate((id) => {
    if (localStorage.getItem('activeCompanyId') === id) localStorage.removeItem('activeCompanyId');
    localStorage.removeItem('martine-rq-cache-v2');
  }, societe.id);
  console.log(`[société de test] supprimée : ${nom}`);
}
