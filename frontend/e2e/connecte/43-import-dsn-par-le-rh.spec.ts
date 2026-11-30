import type { Page } from '@playwright/test';
import { test, expect } from '../helpers/garde';
import { surveiller, verifierPageSaine } from '../helpers/erreurs';

/**
 * E4 (30/11, Expert Pay) : le RH dépose lui-même ses DSN, depuis « Importer des
 * DSN » (/dsn-import). Le compte QA est administrateur plateforme ; on le fait
 * passer pour un RH (ou un compte en consultation) en réécrivant /api/auth/me,
 * comme 23-acces-consultation. Les refus du serveur sont testés à part
 * (backend/tests/unit/dsn_import/test_import_par_un_rh.py).
 *
 * Lecture seule : on n'ouvre pas le dépôt ; la garde vérifie qu'aucune
 * écriture n'est partie.
 */
type Acces = Record<string, unknown> | null | undefined;

async function commeUn(page: Page, role: 'rh' | 'consultation') {
  await page.route('**/api/auth/me', async (route) => {
    const reponse = await route.fetch();
    const moi = await reponse.json();
    const changer = (acces: Acces) =>
      acces ? { ...acces, role: 'rh', lecture_seule: role === 'consultation' } : acces;
    await route.fulfill({
      response: reponse,
      json: {
        ...moi,
        is_platform_admin: false,
        is_super_admin: false,
        role: 'rh',
        consultation: role === 'consultation',
        active_company: changer(moi.active_company),
        accessible_companies: (moi.accessible_companies ?? []).map(changer),
      },
    });
  });
}

test('un RH ouvre « Importer des DSN » : explications et dépôt, sans outils de l’équipe Martine', async ({ page }) => {
  test.setTimeout(180_000);
  const s = surveiller(page);
  await commeUn(page, 'rh');
  await page.goto('/dsn-import');

  await expect(page.getByRole('heading', { name: 'Importer des DSN' })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText('Martine reconnaît chaque société par son SIRET.', { exact: false })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Déposer des DSN' })).toBeVisible();
  // Les outils de l'équipe Martine ne sont pas sur cette page.
  await expect(page.getByText(/couverture DSN|Révoquer|super admin/i)).toHaveCount(0);
  await verifierPageSaine(page, s);
});

test('un compte en consultation ne dépose pas de DSN', async ({ page }) => {
  test.setTimeout(180_000);
  const s = surveiller(page);
  await commeUn(page, 'consultation');
  await page.goto('/dsn-import');

  await expect(page.getByRole('heading', { name: 'Importer des DSN' })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText('L’import des DSN est réservé aux responsables RH', { exact: false })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Déposer des DSN' })).toHaveCount(0);
  await verifierPageSaine(page, s);
});
