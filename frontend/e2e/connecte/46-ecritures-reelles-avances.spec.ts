import type { Page } from '@playwright/test';
import { surveiller, verifierPageSaine } from '../helpers/erreurs';
import { ecrireDans, expect, lireDans, test, type SocieteDeTest } from '../helpers/societeDeTest';

/*
 * Écritures jouées pour de vrai, dans une société de test : avances et acomptes.
 *
 * Le 03/12, « Modifier l'avance » a échoué au premier clic d'Elsa (42703,
 * record "new" has no field "updated_at"). Le même soir (retours d'Elsa, L1),
 * les acomptes d'octobre de LEWIS, versés le 14/10 et saisis le 03/12,
 * n'étaient retenus sur aucun bulletin d'octobre : le versement était proposé
 * au jour, une avance sans versement n'était jamais retenue, « Modifier »
 * faisait repasser une avance « Versée » à « À verser », et les annulées
 * restaient dans la liste.
 *
 * Ici, tout part au vrai serveur et à la vraie base, dans une société de test
 * créée, puis réinitialisée et supprimée par la fixture `societeDeTest`
 * (helpers/societeDeTest.ts), même si le test échoue :
 * 1. le bulletin d'octobre (brouillon) est calculé avant les acomptes ;
 * 2. un acompte d'octobre est créé à l'écran, « Déjà versé le 14/10 » coché
 *    d'office (mois passé) : versé à cette date, le brouillon d'octobre est
 *    recalculé tout seul juste après et le retient (S1b), une fois ;
 * 3. une avance versée en deux fois, corrigée à l'écran au-delà de ses
 *    versements, reste « Versée » ;
 * 4. annulée, elle quitte la liste ; « Afficher les annulées » la remontre.
 *
 * Les écritures jouées sont déclarées dans e2e/ecritures.json : la garde
 * vérifie qu'elles le sont toutes.
 */

type Avance = {
  id: string;
  employee_id: string;
  advance_type: string;
  status: string;
  requested_amount: number;
  approved_amount: number | null;
  remaining_amount: number | null;
  rejection_reason?: string | null;
};
type Versement = { id: string; payment_amount: number; payment_date: string };
type Retenue = { advance_id: string; year: number; month: number; repayment_amount: number };
type Generation = { status: string; message: string; payslip_id?: string | null };

/** Calcule (ou recalcule) le bulletin d'octobre 2026 du salarié ; rend son identifiant. */
async function calculerOctobre(page: Page, societe: SocieteDeTest, employeeId: string): Promise<string> {
  const resultat = await ecrireDans<Generation>(page, societe, 'POST', '/api/actions/generate-payslip', {
    json: {
      employee_id: employeeId,
      year: 2026,
      month: 10,
      // Société de test vierge : ni planning ni reprise posés.
      force_calendrier_incomplet: true,
      partir_de_cumuls_a_zero: true,
    },
  });
  expect(resultat.status, `bulletin d'octobre : ${resultat.message}`).toBe('success');
  expect(resultat.payslip_id, 'identifiant du bulletin d’octobre').toBeTruthy();
  return resultat.payslip_id!;
}

test('avances : acompte d’un mois passé déjà versé, retenu sur son mois ; « Modifier » garde « Versée » ; annulées masquées', async ({
  page,
  societeDeTest: societe,
}) => {
  test.setTimeout(420_000);

  // Un salarié, créé comme par l'écran « Nouveau salarié », sans e-mail. Fiche
  // complète (NIR fictif, naissance, adresse) : sans elle, le bulletin est refusé.
  const salarie = await ecrireDans<{ id: string }>(page, societe, 'POST', '/api/employees', {
    multipart: {
      data: JSON.stringify({
        first_name: 'Camille',
        last_name: 'ACOMPTE',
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

  // 1. Octobre calculé avant les acomptes (comme LEWIS le 02/12).
  await calculerOctobre(page, societe, salarie.id);

  const avances = async () =>
    (await lireDans<Avance[]>(page, societe, '/api/saisies-avances/salary-advances')).filter(
      (a) => a.employee_id === salarie.id,
    );
  const versements = (id: string) =>
    lireDans<Versement[]>(page, societe, `/api/saisies-avances/advances/${id}/payments`);

  // 2. L'acompte d'octobre, créé à l'écran : « Déjà versé le » coché d'office.
  const s = surveiller(page);
  await page.goto('/salary-advances');
  await expect(page.getByRole('heading', { name: 'Avances & acomptes' })).toBeVisible({ timeout: 60_000 });
  await page.getByRole('button', { name: 'Nouvelle avance ou acompte' }).click();
  const formulaire = page.getByRole('dialog', { name: 'Nouvelle avance ou acompte' });
  await expect(formulaire).toBeVisible();
  await formulaire.getByRole('combobox').nth(0).click();
  await page.getByRole('option', { name: 'Acompte sur salaire', exact: true }).click();
  await formulaire.getByRole('combobox').nth(1).click();
  await page.getByRole('option', { name: 'ACOMPTE Camille' }).click();
  await formulaire.locator('#avance-montant').fill('300');
  await formulaire.locator('#avance-date-demandee').fill('2026-10-14');
  const dejaVerse = formulaire.getByRole('checkbox', { name: 'Déjà versé le' });
  await expect(dejaVerse).toBeChecked();
  await expect(formulaire.locator('#avance-date-versement')).toHaveValue('2026-10-14');
  await expect(formulaire.getByText('Retenu sur le bulletin d\'octobre 2026')).toBeVisible();
  await formulaire.getByRole('button', { name: 'Créer', exact: true }).click();
  await expect(formulaire).toBeHidden({ timeout: 60_000 });
  await expect(page.getByText(/versée le 14\/10\/2026/).first()).toBeVisible();

  const acompte = (await avances()).find((a) => a.advance_type === 'acompte_salaire');
  expect(acompte, 'acompte créé').toBeTruthy();
  expect(acompte!.status).toBe('paid');
  expect((await versements(acompte!.id)).map((v) => [Number(v.payment_amount), v.payment_date])).toEqual([
    [300, '2026-10-14'],
  ]);

  // Le brouillon d'octobre est recalculé tout seul juste après la création
  // (S1b) : il retient déjà l'acompte, sans régénération à la main.
  await expect(page.getByText(/octobre 2026 \(brouillon\) recalculé avec ce changement/).first()).toBeVisible();
  const bulletinsDOctobre = (await lireDans<{ id: string; year: number; month: number }[]>(
    page,
    societe,
    `/api/employees/${salarie.id}/payslips`,
  )).filter((b) => b.year === 2026 && b.month === 10);
  expect(bulletinsDOctobre, 'un seul bulletin d’octobre').toHaveLength(1);
  expect(
    (await lireDans<Retenue[]>(page, societe, `/api/saisies-avances/payslips/${bulletinsDOctobre[0].id}/advance-repayments`))
      .filter((r) => r.advance_id === acompte!.id)
      .map((r) => Number(r.repayment_amount)),
  ).toEqual([300]);

  // Octobre, régénéré encore, retient l'acompte une fois, pas deux.
  const octobre = await calculerOctobre(page, societe, salarie.id);
  const retenuesDOctobre = () =>
    lireDans<Retenue[]>(page, societe, `/api/saisies-avances/payslips/${octobre}/advance-repayments`);
  expect(
    (await retenuesDOctobre())
      .filter((r) => r.advance_id === acompte!.id)
      .map((r) => [r.year, r.month, Number(r.repayment_amount)]),
  ).toEqual([[2026, 10, 300]]);

  // 3. Une avance versée en deux fois (200 + 300 €), corrigée à 600 € à l'écran :
  // elle reste « Versée » (elle repassait « À verser »).
  const avance = await ecrireDans<Avance>(page, societe, 'POST', '/api/saisies-avances/salary-advances', {
    json: {
      employee_id: salarie.id,
      requested_amount: 500,
      requested_date: '2026-10-14',
      advance_type: 'avance_salaire',
    },
  });
  expect(avance.status).toBe('approved');
  for (const [montant, jour] of [
    [200, '2026-10-14'],
    [300, '2026-10-15'],
  ] as const) {
    await ecrireDans(page, societe, 'POST', '/api/saisies-avances/advance-payments', {
      json: { advance_id: avance.id, payment_amount: montant, payment_date: jour, payment_method: 'virement' },
    });
  }
  await page.reload();
  const ligne = page.getByRole('row').filter({ hasText: 'Avance sur salaire' });
  await expect(ligne).toHaveCount(1, { timeout: 60_000 });
  await expect(ligne).toContainText('Versée');
  await ligne.getByRole('button', { name: 'Modifier', exact: true }).click();
  const modifier = page.getByRole('dialog', { name: 'Modifier l’avance' });
  await expect(modifier).toBeVisible();
  // Tapé au clavier, comme Elsa : le champ transforme la frappe (virgule, décimales).
  await modifier.locator('#avance-montant-edit').click();
  await page.keyboard.press('ControlOrMeta+a');
  await page.keyboard.press('Backspace');
  await page.keyboard.type('600');
  await modifier.getByRole('button', { name: 'Enregistrer' }).click();
  await expect(modifier).toBeHidden();
  await expect(page.getByText('Avance modifiée').first()).toBeVisible();
  await expect(ligne).toContainText('600.00€');
  await expect(ligne).toContainText('Versée');
  const modifiee = await lireDans<Avance>(page, societe, `/api/saisies-avances/salary-advances/${avance.id}`);
  expect([Number(modifiee.requested_amount), Number(modifiee.approved_amount), modifiee.status]).toEqual([
    600,
    600,
    'paid',
  ]);

  // 4. « Annuler l'avance » : elle quitte la liste, « Afficher les annulées » la remontre.
  await ligne.getByRole('button', { name: "Annuler l'avance", exact: true }).click();
  const annuler = page.getByRole('dialog', { name: 'Annuler cette avance ?' });
  await expect(annuler).toBeVisible();
  await annuler.locator('#avance-motif-annulation').fill('Saisie en double');
  await annuler.getByRole('button', { name: 'Annuler l’avance' }).click();
  // « Modifier » vient de relancer le calcul d'octobre : l'annulation attend son verrou.
  await expect(annuler).toBeHidden({ timeout: 60_000 });
  await expect(page.getByText('Avance annulée').first()).toBeVisible();
  await expect(ligne).toHaveCount(0);
  await page.getByRole('button', { name: /Afficher les annulées/ }).click();
  await expect(ligne).toHaveCount(1);
  await expect(ligne).toContainText('Annulée');
  await expect(ligne).toContainText('Saisie en double');

  const annulee = await lireDans<Avance>(page, societe, `/api/saisies-avances/salary-advances/${avance.id}`);
  expect(annulee.status).toBe('rejected');
  expect(await versements(avance.id)).toEqual([]);

  // Octobre, régénéré, garde l'acompte et rien de l'avance annulée.
  const octobreFinal = await calculerOctobre(page, societe, salarie.id);
  const retenues = await lireDans<Retenue[]>(
    page,
    societe,
    `/api/saisies-avances/payslips/${octobreFinal}/advance-repayments`,
  );
  expect(retenues.map((r) => [r.advance_id, Number(r.repayment_amount)])).toEqual([[acompte!.id, 300]]);

  await verifierPageSaine(page, s);
});
