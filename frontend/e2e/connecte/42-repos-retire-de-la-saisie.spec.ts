import type { Page } from '@playwright/test';
import { test, expect } from '../helpers/garde';
import { surveiller, verifierPageSaine } from '../helpers/erreurs';
import { API_URL } from '../helpers/env';

/**
 * Retour d'Elsa du 30/11 : « il faut supprimer le repos/récup, ça amène à des
 * erreurs ». Un jour travaillé ouvert depuis la vue Planning ne propose plus
 * « Repos » ; les autres types restent (École, Absence non rémunérée…).
 *
 * Lecture seule : la garde vérifie qu'aucune écriture n'est partie.
 */
async function entetes(page: Page) {
  const { jeton, societe } = await page.evaluate(() => ({
    jeton: localStorage.getItem('authToken'),
    societe: localStorage.getItem('activeCompanyId'),
  }));
  return { Authorization: `Bearer ${jeton}`, ...(societe ? { 'X-Active-Company': societe } : {}) };
}

async function choisirSociete(page: Page, nom: RegExp) {
  await page.goto('/');
  const societes = (await (
    await page.request.get(`${API_URL}/api/users/my-companies`, { headers: await entetes(page) })
  ).json()) as { company_id: string; company_name?: string }[];
  const soc = societes.find((c) => nom.test(c.company_name ?? ''));
  expect(soc, `la société ${nom} du compte QA`).toBeTruthy();
  await page.evaluate((id) => {
    localStorage.setItem('activeCompanyId', id);
    localStorage.removeItem('martine-rq-cache-v2');
  }, soc!.company_id);
}

test('« Repos » n’est plus proposé à la saisie d’un jour travaillé', async ({ page }) => {
  test.setTimeout(240_000);
  await page.addInitScript(() => {
    if (window.top === window) localStorage.removeItem('martine-rq-cache-v2');
  });
  const s = surveiller(page);

  await choisirSociete(page, /^lewis/i);
  // Décembre 2026 : planning à 7 h du lundi au vendredi ; le mardi 1er est travaillé.
  // Première semaine du mois : la vue s'ouvre sur la semaine en cours quand le mois
  // affiché est le mois courant (rouge du 27 au 31/12).
  await page.goto('/schedules?month=2026-12');
  await page.getByRole('tab').first().click({ timeout: 60_000 });
  const jour = page.getByRole('button', { name: /^Éditer le 1 pour / }).first();
  await expect(jour).toBeVisible({ timeout: 60_000 });
  await jour.click();

  await expect(page.getByRole('button', { name: 'École', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Abs. non payée', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: /^Repos/ })).toHaveCount(0);

  await page.keyboard.press('Escape');
  await verifierPageSaine(page, s);
});
