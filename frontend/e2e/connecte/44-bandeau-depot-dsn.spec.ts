import type { Page } from '@playwright/test';
import { test, expect } from '../helpers/societeDeTest';
import { surveiller, verifierPageSaine } from '../helpers/erreurs';
import { API_URL } from '../helpers/env';

/**
 * Demande d'Alexandre du 01/12 : un bandeau rouge, très visible, sur le tableau
 * de bord, pour le dépôt des DSN. Il s'affiche sur une société sans salarié
 * (point de départ de l'expert-comptable) et jamais sur une société qui a des
 * salariés (LEWIS).
 *
 * Indépendant des données (04/12 : « Société test vierge » a été remplie et
 * renommée par un dépôt DSN) : la société sans salarié est une société de test
 * créée par le test, puis réinitialisée et supprimée (helpers/societeDeTest.ts).
 * Rien d'autre n'est écrit : la garde le vérifie.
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

test('le bandeau rouge du dépôt des DSN : société sans salarié oui, LEWIS non', async ({ page, societeDeTest }) => {
  test.setTimeout(240_000);
  await page.addInitScript(() => {
    if (window.top === window) localStorage.removeItem('martine-rq-cache-v2');
  });
  const s = surveiller(page);

  // La société de test, sans salarié, est déjà la société active (fixture).
  await page.goto('/');
  const bandeau = page.getByRole('region', { name: 'Dépôt des DSN' });
  await expect(bandeau).toBeVisible({ timeout: 60_000 });
  await expect(bandeau).toContainText(societeDeTest.nom);
  await expect(bandeau.getByRole('link', { name: /Déposer des DSN/ })).toHaveAttribute('href', '/dsn-import');

  await choisirSociete(page, /^lewis/i);
  await page.goto('/');
  // Le tableau de bord de LEWIS est chargé (effectif affiché) sans bandeau.
  await expect(page.getByText(/effectif/i).first()).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole('region', { name: 'Dépôt des DSN' })).toHaveCount(0);

  await verifierPageSaine(page, s);
});
