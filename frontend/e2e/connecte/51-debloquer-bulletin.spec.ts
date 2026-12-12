import { surveiller, verifierPageSaine } from '../helpers/erreurs';
import { ecrireDans, expect, lireDans, test } from '../helpers/societeDeTest';

/*
 * Retour du 11/12/2026 : un bulletin validé ne pouvait plus être corrigé. Joué
 * pour de vrai dans une société de test créée, puis réinitialisée et supprimée
 * par la fixture `societeDeTest`, même si le test échoue.
 *
 * 1. Octobre est calculé puis validé.
 * 2. « Débloquer », à l'écran : la fenêtre dit les conséquences ; le bulletin
 *    repasse en brouillon sans changer d'un centime.
 * 3. L'historique garde la version validée, avec le motif.
 * 4. Régénéré puis validé de nouveau : même net.
 *
 * Les écritures jouées sont déclarées dans e2e/ecritures.json.
 */

type Generation = { status: string; message: string; payslip_id?: string | null };
type Bulletin = {
  id: string;
  status: string;
  net_a_payer?: number | null;
  payslip_data?: { net_a_payer?: number | null } | null;
  peut_etre_debloque?: boolean;
};
type Version = { changes_summary: string };

const net = (b: Bulletin) => Number(b.payslip_data?.net_a_payer ?? b.net_a_payer);

test('société de test : débloquer un bulletin validé, le régénérer et le valider de nouveau', async ({
  page,
  societeDeTest: societe,
}, testInfo) => {
  test.setTimeout(300_000);

  const salarie = await ecrireDans<{ id: string }>(page, societe, 'POST', '/api/employees', {
    multipart: {
      data: JSON.stringify({
        first_name: 'Camille',
        last_name: 'DEBLOCAGE',
        nir: '290017505612320',
        date_naissance: '1990-01-15',
        adresse: { rue: '1 rue de l’Essai', code_postal: '75001', ville: 'Paris' },
        job_title: 'Opératrice QA',
        hire_date: '2026-09-01',
        contract_type: 'CDI',
        statut: 'Non-Cadre',
        is_temps_partiel: false,
        duree_hebdomadaire: 35,
        salaire_de_base: { valeur: 2000 },
        classification_conventionnelle: {},
        specificites_paie: {},
        email: null,
      }),
      generate_pdf_contract: 'false',
    },
  });

  const calculer = async () => {
    const r = await ecrireDans<Generation>(page, societe, 'POST', '/api/actions/generate-payslip', {
      json: {
        employee_id: salarie.id,
        year: 2026,
        month: 10,
        // Société de test vierge : ni planning ni reprise posés.
        force_calendrier_incomplet: true,
        partir_de_cumuls_a_zero: true,
      },
    });
    expect(r.status, `bulletin d'octobre : ${r.message}`).toBe('success');
    return r.payslip_id!;
  };
  const lire = (id: string) => lireDans<Bulletin>(page, societe, `/api/payslips/${id}`);

  // 1. Octobre, calculé puis validé.
  const id = await calculer();
  await ecrireDans(page, societe, 'POST', `/api/payslips/${id}/validate`);
  const valide = await lire(id);
  expect(valide.status).toBe('valide');
  expect(valide.peut_etre_debloque).toBe(true);
  expect(net(valide)).toBeGreaterThan(0);

  // 2. « Débloquer », à l'écran.
  const s = surveiller(page);
  await page.goto(`/payslips/${id}/edit`);
  await expect(page.getByText(/^Bulletin validé/).first()).toBeVisible({ timeout: 60_000 });
  await page.screenshot({ path: testInfo.outputPath('bulletin-valide.png') });
  await page.getByTestId('debloquer-bulletin').click();
  const fenetre = page.getByTestId('debloquer-bulletin-fenetre');
  await expect(fenetre).toContainText('Le bulletin repasse en brouillon');
  await expect(fenetre).toContainText('La version validée reste dans l’onglet « Historique »');
  await fenetre.getByLabel(/Pourquoi/).fill('Prime d’ancienneté à corriger');
  await page.screenshot({ path: testInfo.outputPath('fenetre-debloquer.png') });
  await fenetre.getByRole('button', { name: 'Débloquer le bulletin' }).click();
  await expect(fenetre).toBeHidden({ timeout: 60_000 });
  await expect(page.getByText('Bulletin débloqué').first()).toBeVisible();
  await expect(page.getByRole('button', { name: 'Valider le bulletin' })).toBeVisible();
  await expect(page.getByTestId('debloquer-bulletin')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('bulletin-debloque.png') });

  const debloque = await lire(id);
  expect(debloque.status).toBe('brouillon');
  expect(debloque.peut_etre_debloque).toBe(false);
  expect(net(debloque)).toBe(net(valide));

  // 3. La version validée est gardée, avec son motif.
  const versions = await lireDans<Version[]>(page, societe, `/api/payslips/${id}/history`);
  expect(versions.map((v) => v.changes_summary).join(' | ')).toContain('Prime d’ancienneté à corriger');

  // 4. Régénéré, puis validé de nouveau : même net.
  expect(await calculer()).toBe(id);
  expect(net(await lire(id))).toBe(net(valide));
  await ecrireDans(page, societe, 'POST', `/api/payslips/${id}/validate`);
  expect((await lire(id)).status).toBe('valide');

  await verifierPageSaine(page, s);
});
