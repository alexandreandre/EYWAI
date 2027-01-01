import { test as setup, expect } from '@playwright/test';
import { API_URL, estSocieteQa, etatAuth } from './helpers/env';

/**
 * Se connecte via la vraie page de login (POST /api/auth/login), une fois par
 * ouvrier, et sauvegarde chaque session (localStorage : authToken /
 * refreshToken) pour les tests du projet « connecte ». Si la connexion échoue,
 * aucun de ces tests ne part : la suite est rouge en une minute environ.
 */
setup('connexion du compte QA', async ({ browser }, testInfo) => {
  const email = process.env.E2E_QA_EMAIL!;
  const motDePasse = process.env.E2E_QA_PASSWORD!;

  for (let ouvrier = 0; ouvrier < testInfo.config.workers; ouvrier += 1) {
    const contexte = await browser.newContext();
    const page = await contexte.newPage();
    await page.goto('/login');
    await expect(page.locator('#login-username')).toBeVisible();
    await page.locator('#login-username').fill(email);
    await page.locator('#login-password').fill(motDePasse);
    await page.getByRole('button', { name: /se connecter/i }).click();

    // Connexion réussie = on quitte /login et l'app pose son jeton.
    await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 30_000 });
    await expect
      .poll(async () => page.evaluate(() => Boolean(window.localStorage.getItem('authToken'))), {
        timeout: 15_000,
      })
      .toBe(true);

    // La même société de départ pour tous les tests. Sans elle, l'application
    // prend la première de la liste, parfois une société qu'un autre test va
    // supprimer.
    const jeton = await page.evaluate(() => window.localStorage.getItem('authToken'));
    const reponse = await page.request.get(`${API_URL}/api/users/my-companies`, {
      headers: { Authorization: `Bearer ${jeton}` },
    });
    expect(reponse.ok(), 'GET /api/users/my-companies').toBeTruthy();
    const societes = (await reponse.json()) as { company_id: string; company_name?: string | null }[];
    const depart = societes.find((s) => !estSocieteQa(s.company_name))?.company_id;
    expect(Boolean(depart), 'une société pour le compte QA').toBe(true);
    await page.evaluate((id) => window.localStorage.setItem('activeCompanyId', id!), depart);

    await contexte.storageState({ path: etatAuth(ouvrier) });
    await contexte.close();
  }
});
