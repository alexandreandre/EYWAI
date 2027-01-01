import fs from 'node:fs';
import type { Download, Locator, Page } from '@playwright/test';
import { test, expect } from '../helpers/garde';
import { surveiller, verifierPageSaine } from '../helpers/erreurs';
import { API_URL, estSocieteQa } from '../helpers/env';

/**
 * Retours de la séance du 04/12/2026, lots en ligne (paie-2026-12-05.1), en
 * lecture seule sur de vraies sociétés du compte QA :
 * 1. Bulletin : « Détail » depuis l'écran de paie, onglet « Détail » (brut,
 *    cotisations avec base et taux, net à payer, heures, compteurs, cumuls,
 *    impression PDF) ; onglet « Corriger » : congés payés N et N-1 du bulletin.
 * 2. Fiche individuelle détaillée, en Excel puis en PDF.
 * 3. État récapitulatif du mois depuis l'écran de paie, Excel puis PDF.
 * 4. Primes : chercher un salarié filtre la liste (« N saisies affichées sur M »).
 *
 * Rien n'est écrit : toute écriture partie de l'écran serait bloquée par la
 * garde (helpers/garde.ts) et ferait échouer le test. Les fichiers sont
 * téléchargés par des lectures (GET). Aucune donnée nominative ici : tout est
 * trouvé par l'API. Les écritures de ces lots (copie d'un mois, semaine type,
 * prévoyance d'office, IBAN, congés à plusieurs) sont jouées pour de vrai par
 * la 48, dans une société de test.
 */

type Societe = { company_id: string; company_name?: string | null };
type Salarie = {
  id: string;
  first_name: string;
  last_name: string;
  nom_usage?: string | null;
  employment_status?: string | null;
};
/** Le nom que les listes affichent : nom d'usage s'il existe. */
const nomDeFamille = (e: Salarie) => e.nom_usage?.trim() || e.last_name;
type BulletinDuSalarie = { id: string; year: number; month: number };
type Saisie = { id: string; employee_id: string; name: string };
type Detail = {
  net: { net_a_payer: number | null };
  compteurs: { colonnes: { titre: string; solde: number | null; unite: string }[] } | null;
};

async function entetes(page: Page) {
  const { jeton, societe } = await page.evaluate(() => ({
    jeton: localStorage.getItem('authToken'),
    societe: localStorage.getItem('activeCompanyId'),
  }));
  return { Authorization: `Bearer ${jeton}`, ...(societe ? { 'X-Active-Company': societe } : {}) };
}

/** Lecture seule de l'API, avec la session et la société actives de la page. */
async function lire<T>(page: Page, chemin: string): Promise<T> {
  const r = await page.request.get(`${API_URL}${chemin}`, { headers: await entetes(page) });
  expect(r.ok(), `GET ${chemin.split('?')[0]} → ${r.status()}`).toBeTruthy();
  return (await r.json()) as T;
}

/** Lecture seule pour une société donnée ; `null` si refusée. */
async function lireChez<T>(page: Page, societe: string, chemin: string): Promise<T | null> {
  const { Authorization } = await entetes(page);
  const r = await page.request.get(`${API_URL}${chemin}`, {
    headers: { Authorization, 'X-Active-Company': societe },
    failOnStatusCode: false,
  });
  return r.ok() ? ((await r.json()) as T) : null;
}

/** Page légère de l'origine de l'application : la société active s'y change sans écran ouvert. */
const PAGE_LEGERE = '/robots.txt';

async function societesDuCompte(page: Page): Promise<Societe[]> {
  if (new URL(page.url().startsWith('http') ? page.url() : 'about:blank').pathname !== PAGE_LEGERE) {
    await page.goto(PAGE_LEGERE);
  }
  return (await lire<Societe[]>(page, '/api/users/my-companies')).filter((c) => !estSocieteQa(c.company_name));
}

async function activer(page: Page, societe: string) {
  if (new URL(page.url()).pathname !== PAGE_LEGERE) await page.goto(PAGE_LEGERE);
  await page.evaluate((id) => {
    localStorage.setItem('activeCompanyId', id);
    localStorage.removeItem('martine-rq-cache-v2');
  }, societe);
}

const deux = (n: number) => String(n).padStart(2, '0');

/** Montant comme l'écran l'écrit : deux décimales, espaces simples entre les milliers. */
function montant(valeur: number): string {
  return new Intl.NumberFormat('fr-FR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    .format(valeur)
    .replace(/[\u202f\u00a0]/g, ' ');
}

/** Un téléchargement déclenché par `geste` : son nom et ses premiers octets. */
async function telecharger(page: Page, geste: () => Promise<void>): Promise<{ nom: string; octets: Buffer }> {
  const [fichier] = await Promise.all([page.waitForEvent('download', { timeout: 90_000 }), geste()]);
  const chemin = await (fichier as Download).path();
  expect(chemin, `fichier ${fichier.suggestedFilename()} reçu`).toBeTruthy();
  return { nom: fichier.suggestedFilename(), octets: fs.readFileSync(chemin!) };
}

/** Un .xlsx est une archive zip non vide ; un .pdf commence par %PDF. */
function verifierFichier({ nom, octets }: { nom: string; octets: Buffer }, format: 'xlsx' | 'pdf') {
  expect(nom, 'extension du fichier').toMatch(new RegExp(`\\.${format}$`));
  expect(octets.length, `${nom} non vide`).toBeGreaterThan(500);
  if (format === 'xlsx') expect(octets.subarray(0, 2).toString('latin1'), `${nom} : archive Excel`).toBe('PK');
  else expect(octets.subarray(0, 4).toString('latin1'), `${nom} : document PDF`).toBe('%PDF');
}

/** La cellule n'est ni vide ni « — » : un nombre y est écrit. */
async function nombreEcrit(cellule: Locator): Promise<boolean> {
  const texte = (await cellule.innerText()).trim();
  return /\d/.test(texte) && texte !== '—';
}

test('bulletin : « Détail » ligne par ligne, congés N et N-1 dans « Corriger », fiche individuelle et état récapitulatif téléchargés', async ({
  page,
}) => {
  test.setTimeout(420_000);
  await page.addInitScript(() => {
    if (window.top === window) localStorage.removeItem('martine-rq-cache-v2');
  });
  const s = surveiller(page);

  // LEWIS, qui a des bulletins : le mois le plus récent qui en porte.
  const lewis = (await societesDuCompte(page)).find((c) => /^lewis/i.test(c.company_name ?? ''));
  expect(lewis, 'la société LEWIS du compte QA').toBeTruthy();
  await activer(page, lewis!.company_id);
  const salaries = (await lire<Salarie[]>(page, '/api/employees')).filter((e) => e.employment_status === 'actif');
  expect(salaries.length, 'des salariés actifs à LEWIS').toBeGreaterThan(0);
  const moisVus = new Map<string, number>();
  for (const e of salaries.slice(0, 8)) {
    for (const b of await lire<BulletinDuSalarie[]>(page, `/api/employees/${e.id}/payslips`)) {
      const cle = `${b.year}-${deux(b.month)}`;
      moisVus.set(cle, (moisVus.get(cle) ?? 0) + 1);
    }
  }
  const mois = [...moisVus.keys()].filter((m) => m <= '2026-12').sort().pop();
  expect(mois, 'un mois avec des bulletins à LEWIS').toBeTruthy();
  console.log(`[bulletin] LEWIS, ${mois} (${moisVus.get(mois!)} bulletins vus sur ${Math.min(8, salaries.length)} salariés)`);

  // Écran de paie du mois : l'état récapitulatif, en Excel puis en PDF.
  await page.goto(`/payroll?view=month&month=${mois}`);
  const ouvrirDetail = page.getByTestId('ouvrir-detail-bulletin');
  await expect(ouvrirDetail.first()).toBeVisible({ timeout: 120_000 });

  // La barre du mois est rendue deux fois (écran large et étroit) : le bouton visible.
  const boutonEtat = page.getByTestId('etat-recapitulatif').filter({ visible: true }).first();
  await expect(boutonEtat).toBeEnabled({ timeout: 60_000 });
  await boutonEtat.click();
  let fenetreEtat = page.getByTestId('etat-recapitulatif-fenetre');
  await expect(fenetreEtat).toBeVisible();
  await expect(fenetreEtat.getByLabel('Mois')).toHaveValue(mois!);
  verifierFichier(await telecharger(page, () => fenetreEtat.getByTestId('etat-telecharger').click()), 'xlsx');
  await expect(fenetreEtat).toBeHidden();
  await boutonEtat.click();
  fenetreEtat = page.getByTestId('etat-recapitulatif-fenetre');
  await fenetreEtat.getByTestId('etat-format-pdf').click();
  verifierFichier(await telecharger(page, () => fenetreEtat.getByTestId('etat-telecharger').click()), 'pdf');
  await expect(fenetreEtat).toBeHidden();

  // « Détail » : l'onglet Détail du bulletin.
  await ouvrirDetail.first().click();
  await expect(page).toHaveURL(/\/payslips\/[^/]+\/edit\?onglet=detail/, { timeout: 30_000 });
  const bulletinId = decodeURIComponent(new URL(page.url()).pathname.split('/')[2]);
  const detailApi = await lire<Detail>(page, `/api/payslips/${bulletinId}/detail`);
  const { employee_id: salarieId } = await lire<{ employee_id: string }>(page, `/api/payslips/${bulletinId}`);

  const detail = page.getByTestId('detail-bulletin');
  await expect(detail).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole('tab', { name: 'Détail' })).toHaveAttribute('aria-selected', 'true');
  await expect(detail.getByTestId('detail-brut')).toBeVisible();
  await expect(detail.getByTestId('detail-brut')).toContainText(/\d/);

  // Au moins une cotisation avec sa base et un taux écrits.
  const cotisations = detail.locator('[data-testid^="detail-cotisation:"]');
  expect(await cotisations.count(), 'des lignes de cotisation').toBeGreaterThan(0);
  let avecBaseEtTaux = 0;
  for (const ligne of await cotisations.all()) {
    const cellules = ligne.getByRole('cell');
    if ((await nombreEcrit(cellules.nth(1))) && ((await nombreEcrit(cellules.nth(2))) || (await nombreEcrit(cellules.nth(4))))) {
      avecBaseEtTaux += 1;
    }
  }
  expect(avecBaseEtTaux, 'cotisations avec base et taux').toBeGreaterThan(0);

  // Net à payer : celui du bulletin enregistré.
  expect(detailApi.net.net_a_payer, 'net à payer du bulletin').not.toBeNull();
  await expect(detail.getByTestId('detail-net-a-payer')).toContainText(montant(detailApi.net.net_a_payer!));
  await expect(detail.getByTestId('detail-heures')).toBeVisible();
  await expect(detail.getByTestId('detail-cumuls')).toBeVisible();

  // Compteurs de congés : CP N et CP N-1, s'ils sont sur le bulletin.
  const titres = (detailApi.compteurs?.colonnes ?? []).map((c) => c.titre);
  expect(titres, 'compteurs CP N et CP N-1 sur le bulletin').toEqual(expect.arrayContaining(['CP N', 'CP N-1']));
  const soldeN = await detail.getByTestId('detail-compteur:CP N:solde').innerText();
  const soldeN1 = await detail.getByTestId('detail-compteur:CP N-1:solde').innerText();
  expect(soldeN).toMatch(/\d/);

  // Impression du détail : un PDF.
  verifierFichier(await telecharger(page, () => detail.getByTestId('detail-imprimer').click()), 'pdf');

  // Onglet « Corriger » : les congés du bulletin, N et N-1, les mêmes que le détail.
  await page.getByRole('tab', { name: 'Corriger' }).click();
  const conges = page.getByTestId('conges-du-bulletin');
  await expect(conges).toBeVisible({ timeout: 30_000 });
  await expect(conges.getByTestId('conges-solde:CP N')).toHaveText(soldeN);
  await expect(conges.getByTestId('conges-solde:CP N-1')).toHaveText(soldeN1);

  // Fiche individuelle du salarié, détaillée : Excel, puis PDF.
  await page.goto(`/employees/${salarieId}`);
  const ouvrirFiche = page.getByTestId('ouvrir-fiche-individuelle');
  await expect(ouvrirFiche).toBeVisible({ timeout: 60_000 });
  await ouvrirFiche.click();
  let fenetreFiche = page.getByTestId('fiche-individuelle-fenetre');
  await expect(fenetreFiche).toBeVisible();
  await fenetreFiche.getByTestId('fiche-mode-detaille').click();
  await expect(fenetreFiche.getByTestId('fiche-mode-detaille')).toBeChecked();
  await expect(fenetreFiche.getByTestId('fiche-brouillons')).toBeVisible();
  verifierFichier(await telecharger(page, () => fenetreFiche.getByTestId('fiche-telecharger').click()), 'xlsx');
  await expect(fenetreFiche).toBeHidden();
  await ouvrirFiche.click();
  fenetreFiche = page.getByTestId('fiche-individuelle-fenetre');
  await fenetreFiche.getByTestId('fiche-mode-detaille').click();
  await fenetreFiche.getByTestId('fiche-format-pdf').click();
  verifierFichier(await telecharger(page, () => fenetreFiche.getByTestId('fiche-telecharger').click()), 'pdf');
  await expect(fenetreFiche).toBeHidden();

  await verifierPageSaine(page, s);
});

test('primes : chercher un salarié filtre la liste et dit « N saisies affichées sur M »', async ({ page }) => {
  test.setTimeout(300_000);
  await page.addInitScript(() => {
    if (window.top === window) localStorage.removeItem('martine-rq-cache-v2');
  });
  const s = surveiller(page);

  // Une société et un mois où au moins deux salariés ont des saisies.
  let choix: { societe: string; mois: string; salarie: Salarie; siennes: number; total: number } | null = null;
  for (const societe of await societesDuCompte(page)) {
    for (const [annee, m] of [
      [2026, 11],
      [2026, 10],
    ] as const) {
      const saisies = await lireChez<Saisie[]>(page, societe.company_id, `/api/monthly-inputs?year=${annee}&month=${m}`);
      if (!saisies || new Set(saisies.map((x) => x.employee_id)).size < 2) continue;
      const salaries = (await lireChez<Salarie[]>(page, societe.company_id, '/api/employees')) ?? [];
      const parSalarie = new Map<string, number>();
      for (const x of saisies) parSalarie.set(x.employee_id, (parSalarie.get(x.employee_id) ?? 0) + 1);
      // Un nom de famille qui ne désigne qu'un salarié de la liste.
      const salarie = salaries.find(
        (e) =>
          parSalarie.has(e.id) &&
          nomDeFamille(e) &&
          salaries.filter((x) => parSalarie.has(x.id) && nomDeFamille(x) === nomDeFamille(e)).length === 1,
      );
      if (!salarie) continue;
      choix = {
        societe: societe.company_id,
        mois: `${annee}-${deux(m)}`,
        salarie,
        siennes: parSalarie.get(salarie.id)!,
        total: saisies.length,
      };
      break;
    }
    if (choix) break;
  }
  expect(choix, 'une société dont deux salariés ont des saisies en octobre ou novembre 2026').toBeTruthy();
  const { societe, mois, salarie, siennes, total } = choix!;
  console.log(`[primes] ${mois} : ${siennes} saisie(s) du salarié choisi sur ${total}`);
  await activer(page, societe);

  await page.goto(`/saisies?month=${mois}`);
  const filtres = page.getByTestId('filtres-primes');
  await expect(filtres).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId('filtre-primes-compte')).toHaveCount(0);

  await filtres.getByTestId('filtre-primes-salarie').click();
  await page.getByPlaceholder('Rechercher un salarié…').fill(nomDeFamille(salarie));
  await page
    .getByRole('option', { name: new RegExp(`${nomDeFamille(salarie).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')} `) })
    .first()
    .click();

  await expect(page).toHaveURL(new RegExp(`employee=${salarie.id}`));
  const attendu = `${siennes === 1 ? '1 saisie affichée' : `${siennes} saisies affichées`} sur ${total} ce mois-ci.`;
  await expect(page.getByTestId('filtre-primes-compte')).toHaveText(attendu, { timeout: 30_000 });
  await expect(filtres.getByTestId('filtre-primes-salarie')).toContainText(nomDeFamille(salarie));

  // Rouverte, la liste repart d'une recherche vide et propose « Tous les
  // salariés » (elle gardait le nom cherché).
  await filtres.getByTestId('filtre-primes-salarie').click();
  await expect(page.getByPlaceholder('Rechercher un salarié…')).toHaveValue('');
  await expect(page.getByRole('option', { name: 'Tous les salariés' })).toBeVisible();
  await page.keyboard.press('Escape');

  // « Voir tout le mois » rend la liste entière.
  await page.getByRole('button', { name: 'Voir tout le mois' }).click();
  await expect(page.getByTestId('filtre-primes-compte')).toHaveCount(0);
  await expect(page).not.toHaveURL(/employee=/);

  await verifierPageSaine(page, s);
});
