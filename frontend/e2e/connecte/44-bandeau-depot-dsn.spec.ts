import type { Page } from '@playwright/test';
import { test, expect } from '../helpers/garde';
import { surveiller, verifierPageSaine } from '../helpers/erreurs';
import { API_URL } from '../helpers/env';

/**
 * Demande d'Alexandre du 01/12 : un bandeau rouge, très visible, sur le tableau
 * de bord, pour le dépôt des DSN. Il s'affiche sur une société sans salarié
 * (« Société test vierge », point de départ de l'expert-comptable) et jamais sur
 * une société qui a des salariés (LEWIS).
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

test('le bandeau rouge du dépôt des DSN : société vierge oui, LEWIS non', async ({ page }) => {
  test.setTimeout(240_000);
  await page.addInitScript(() => {
    if (window.top === window) localStorage.removeItem('martine-rq-cache-v2');
  });
  const s = surveiller(page);

  await choisirSociete(page, /^Société test vierge$/);
  await page.goto('/');
  const bandeau = page.getByRole('region', { name: 'Dépôt des DSN' });
  await expect(bandeau).toBeVisible({ timeout: 60_000 });
  await expect(bandeau.getByRole('link', { name: /Déposer des DSN/ })).toHaveAttribute('href', '/dsn-import');

  await choisirSociete(page, /^lewis/i);
  await page.goto('/');
  // Le tableau de bord de LEWIS est chargé (effectif affiché) sans bandeau.
  await expect(page.getByText(/effectif/i).first()).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole('region', { name: 'Dépôt des DSN' })).toHaveCount(0);

  await verifierPageSaine(page, s);
});
