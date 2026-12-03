import { test, expect } from '../helpers/garde';
import { surveiller, verifierPageSaine } from '../helpers/erreurs';
import {
  ecrireDans,
  fermerLaSocieteDeTest,
  lireDans,
  ouvrirUneSocieteDeTest,
  type SocieteDeTest,
} from '../helpers/societeDeTest';

/*
 * Écritures jouées pour de vrai, dans une société de test : avances et acomptes.
 *
 * Le 03/12, « Modifier l'avance » a échoué au premier clic d'Elsa (42703,
 * record "new" has no field "updated_at") : le versement suit le nouveau
 * montant, et le déclencheur de la table des versements écrivait une colonne
 * absente. Le test du 02/12 (45-lots-02-12) simulait l'enregistrement. Ici, le
 * même parcours part au vrai serveur et à la vraie base, dans une société de
 * test créée, puis réinitialisée et supprimée (helpers/societeDeTest.ts).
 *
 * Les écritures jouées sont déclarées dans e2e/ecritures.json : la garde
 * vérifie qu'elles le sont toutes, et c'est la jumelle réelle des simulations
 * du 02/12.
 */

type Avance = {
  id: string;
  employee_id: string;
  status: string;
  requested_amount: number;
  approved_amount: number | null;
  remaining_amount: number | null;
  rejection_reason?: string | null;
};
type Versement = { id: string; payment_amount: number; payment_date: string };

test('avances : verser, « Modifier », « Annuler l’avance », pour de vrai dans une société de test', async ({ page }) => {
  test.setTimeout(300_000);
  let societe: SocieteDeTest | undefined;
  try {
    societe = await ouvrirUneSocieteDeTest(page);

    // Un salarié, créé comme par l'écran « Nouveau salarié », sans e-mail.
    const salarie = await ecrireDans<{ id: string }>(page, societe, 'POST', '/api/employees', {
      multipart: {
        data: JSON.stringify({
          first_name: 'Camille',
          last_name: 'ACOMPTE',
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

    // L'acompte du 03/12 : 1 027,44 € saisi au lieu de 300 €, versé le 14/10.
    let avance = await ecrireDans<Avance>(page, societe, 'POST', '/api/saisies-avances/salary-advances', {
      json: {
        employee_id: salarie.id,
        requested_amount: 1027.44,
        requested_date: '2026-10-14',
        advance_type: 'acompte_salaire',
      },
    });
    if (avance.status === 'pending') {
      avance = await ecrireDans<Avance>(page, societe, 'PATCH', `/api/saisies-avances/salary-advances/${avance.id}/approve`);
    }
    await ecrireDans(page, societe, 'POST', '/api/saisies-avances/advance-payments', {
      json: { advance_id: avance.id, payment_amount: 1027.44, payment_date: '2026-10-14', payment_method: 'virement' },
    });
    const versements = () => lireDans<Versement[]>(page, societe!, `/api/saisies-avances/advances/${avance.id}/payments`);
    expect((await versements()).map((v) => Number(v.payment_amount))).toEqual([1027.44]);

    // --- « Modifier » à l'écran : 300 €. Le versement suit (c'est lui qui cassait).
    const s = surveiller(page);
    await page.goto('/salary-advances');
    await expect(page.getByRole('heading', { name: 'Avances & acomptes' })).toBeVisible({ timeout: 60_000 });
    const ligne = page.getByRole('row').filter({ hasText: 'Camille ACOMPTE' });
    await expect(ligne).toHaveCount(1, { timeout: 60_000 });
    await expect(ligne).toContainText('1027.44€');
    await ligne.getByRole('button', { name: 'Modifier', exact: true }).click();
    const modifier = page.getByRole('dialog', { name: 'Modifier l’avance' });
    await expect(modifier).toBeVisible();
    // Tapé au clavier, comme Elsa : le champ transforme la frappe (virgule, décimales).
    await modifier.locator('#avance-montant-edit').click();
    await page.keyboard.press('ControlOrMeta+a');
    await page.keyboard.press('Backspace');
    await page.keyboard.type('300');
    await modifier.getByRole('button', { name: 'Enregistrer' }).click();
    await expect(modifier).toBeHidden();
    await expect(page.getByText('Avance modifiée').first()).toBeVisible();
    await expect(ligne).toContainText('300.00€');

    const modifiee = await lireDans<Avance>(page, societe, `/api/saisies-avances/salary-advances/${avance.id}`);
    expect(Number(modifiee.requested_amount)).toBe(300);
    expect(Number(modifiee.approved_amount)).toBe(300);
    expect((await versements()).map((v) => [Number(v.payment_amount), v.payment_date])).toEqual([[300, '2026-10-14']]);

    // --- « Annuler l'avance » à l'écran, avec un motif : statut d'arrêt, versement retiré.
    await ligne.getByRole('button', { name: "Annuler l'avance", exact: true }).click();
    const annuler = page.getByRole('dialog', { name: 'Annuler cette avance ?' });
    await expect(annuler).toBeVisible();
    await annuler.locator('#avance-motif-annulation').fill('Saisie en double');
    await annuler.getByRole('button', { name: 'Annuler l’avance' }).click();
    await expect(annuler).toBeHidden();
    await expect(page.getByText('Avance annulée').first()).toBeVisible();

    const annulee = await lireDans<Avance>(page, societe, `/api/saisies-avances/salary-advances/${avance.id}`);
    expect(annulee.status).toBe('rejected');
    expect(annulee.rejection_reason ?? '').toContain('Saisie en double');
    expect(await versements()).toEqual([]);

    await verifierPageSaine(page, s);
  } finally {
    if (societe) await fermerLaSocieteDeTest(page, societe);
  }
});
