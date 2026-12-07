import { surveiller, verifierPageSaine } from '../helpers/erreurs';
import { ecrireDans, expect, lireDans, test } from '../helpers/societeDeTest';

/*
 * Lot SOLDES, partie modulation (appel du 03/12 : « Donne-nous la main sur les
 * soldes initiaux, on les corrige nous-mêmes, on n'en parle plus »), à jouer
 * pour de vrai dans une société de test créée, puis réinitialisée et supprimée
 * par la fixture `societeDeTest` (helpers/societeDeTest.ts), même si le test
 * échoue.
 *
 * ÉTAT : écrite le 06/12, PAS ENCORE JOUÉE sur le site de test (le commit
 * 9b2960a70 dit « joué dans une société de test » : c'est ce qu'elle fera).
 *
 * Avant : « Solde initial » AJOUTAIT un mouvement au solde repris, daté de
 * l'année en cours. Maintenant, il le REMPLACE pour l'année choisie :
 * 1. le compteur reporté de Cartol (account_all, surplus au-delà du modulé,
 *    plafond 14 h) est réglé dans la société de test ; un salarié y a un
 *    solde repris de 54,55 h (posé par l'API, comme la reprise) ;
 * 2. l'écran le dit avant d'enregistrer : « Remplace le solde repris au
 *    01/01/AAAA (54,55 h) ; les autres mouvements du compteur restent. »,
 *    bouton « Remplacer le solde » ; seule l'année du solde repris est au choix ;
 * 3. 60,25 tapé à la française, lettre par lettre : le serveur répond, le
 *    message dit l'ancien et le nouveau solde ;
 * 4. le détail garde l'ancien, « Remplacé », et le nouveau porte sa note ;
 *    le solde du compteur est 60,25 h, pas 114,80 h ;
 * 5. rouvert, l'écran dit le nouveau solde repris.
 *
 * Les écritures jouées sont déclarées dans e2e/ecritures.json : la garde
 * vérifie qu'elles le sont toutes, et bloque les autres.
 */

type Solde = {
  year: number;
  month: number | null;
  months: (number | null)[];
  movement_count: number;
  hours: number;
  notes: string[];
};
type Mouvement = {
  id: string;
  year: number;
  movement_type: string;
  hours: number;
  status: string;
  note: string | null;
  metadata: Record<string, unknown>;
};

test('société de test : « Solde initial » remplace le solde repris de l’année, l’ancien reste « Remplacé »', async ({
  page,
  societeDeTest: societe,
}) => {
  test.setTimeout(300_000);
  const annee: number = await page.evaluate(() => new Date().getFullYear());

  // 1. Le compteur reporté de Cartol, dans la société de test.
  await ecrireDans(page, societe, 'PATCH', '/api/modulation/settings', {
    json: {
      hour_account_enabled: true,
      hs_routing_policy: 'account_all',
      account_credit_source: 'surplus_over_modulated',
      max_account_balance_hours: 14,
    },
  });

  // Un salarié aux heures, embauché le 1er janvier.
  const salarie = await ecrireDans<{ id: string }>(page, societe, 'POST', '/api/employees', {
    multipart: {
      data: JSON.stringify({
        first_name: 'Camille',
        last_name: 'COMPTEUR',
        nir: '290017505612320',
        date_naissance: '1990-01-15',
        adresse: { rue: '1 rue de l’Essai', code_postal: '75001', ville: 'Paris' },
        job_title: 'Opératrice QA',
        hire_date: `${annee}-01-01`,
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

  // Le solde repris, posé comme la reprise.
  const repris = await ecrireDans<Mouvement>(
    page,
    societe,
    'POST',
    `/api/modulation/employees/${salarie.id}/opening-balance`,
    { json: { hours: 54.55, year: annee, note: 'Solde de récupération repris de l’ancien logiciel' } },
  );
  expect(repris.hours).toBe(54.55);
  expect(await lireDans<Solde[]>(page, societe, `/api/modulation/employees/${salarie.id}/opening-balances`)).toEqual([
    {
      year: annee,
      month: null,
      months: [null],
      movement_count: 1,
      hours: 54.55,
      notes: ['Solde de récupération repris de l’ancien logiciel'],
    },
  ]);

  const s = surveiller(page);

  // 2. L'écran le dit avant d'enregistrer.
  await page.goto(`/suivi-temps-travail?tab=compte-heures&employee=${salarie.id}`);
  const ouvrir = page.getByRole('button', { name: 'Solde initial', exact: true });
  await expect(ouvrir).toBeVisible({ timeout: 90_000 });
  await ouvrir.click();
  const dialogue = page.getByRole('dialog');
  await expect(dialogue.getByLabel('Année')).toHaveValue(String(annee));
  await expect(dialogue.getByLabel('Année').locator('option')).toHaveCount(1);
  await expect(dialogue.getByTestId('solde-initial-remplace')).toHaveText(
    `Remplace le solde repris au 01/01/${annee} (54,55 h) ; les autres mouvements du compteur restent.`,
    { timeout: 30_000 },
  );
  const remplacer = dialogue.getByRole('button', { name: 'Remplacer le solde' });
  await expect(remplacer).toBeDisabled();

  // 3. 60,25 tapé à la française, lettre par lettre.
  await dialogue.getByLabel('Heures de repos').click();
  await page.keyboard.type('60,25');
  await expect(dialogue.getByLabel('Heures de repos')).toHaveValue('60,25');
  await expect(remplacer).toBeEnabled();
  const reponse = page.waitForResponse(
    (r) => r.request().method() === 'POST' && /\/opening-balance$/.test(new URL(r.url()).pathname),
  );
  await remplacer.click();
  const r = await reponse;
  expect(r.status(), await r.text()).toBe(200);
  const nouveau = (await r.json()) as Mouvement;
  expect(nouveau.hours).toBe(60.25);
  expect(nouveau.year).toBe(annee);
  expect(nouveau.note).toBe('Remplace le solde repris (54,55 h)');
  await expect(
    page.locator('[data-zone-notifications] li').filter({ hasText: 'Solde initial enregistré' }),
  ).toContainText(`Solde initial ${annee} : 54,55 h remplacé par 60,25 h.`);
  await expect(dialogue).toHaveCount(0);

  // 4. Le détail garde l'ancien, « Remplacé » ; un seul solde initial compte.
  const lignes = page.getByTestId('mouvement-du-compteur').filter({ hasText: 'Solde initial' });
  await expect(lignes).toHaveCount(2, { timeout: 30_000 });
  await expect(lignes.filter({ hasText: 'Remplacé' })).toContainText('54.55');
  await expect(lignes.filter({ hasText: 'Validé' })).toContainText('60.25');
  await expect(lignes.filter({ hasText: 'Validé' })).toContainText('Remplace le solde repris (54,55 h)');

  const mouvements = await lireDans<Mouvement[]>(
    page,
    societe,
    `/api/modulation/employees/${salarie.id}/movements?year=${annee}`,
  );
  const ancien = mouvements.find((m) => m.id === repris.id);
  expect(ancien?.status).toBe('cancelled');
  expect(ancien?.metadata.remplace_par).toBe(nouveau.id);
  const solde = await lireDans<{ account_balance_hours: number }>(
    page,
    societe,
    `/api/modulation/employees/${salarie.id}/balance?year=${annee}`,
  );
  expect(solde.account_balance_hours, 'le solde est remplacé, pas additionné (114,80 h)').toBe(60.25);
  expect(await lireDans<Solde[]>(page, societe, `/api/modulation/employees/${salarie.id}/opening-balances`)).toEqual([
    { year: annee, month: null, months: [null], movement_count: 1, hours: 60.25, notes: ['Remplace le solde repris (54,55 h)'] },
  ]);

  // 5. Rouvert : l'écran dit le nouveau solde repris ; on ferme sans rien changer.
  await ouvrir.click();
  await expect(page.getByRole('dialog').getByTestId('solde-initial-remplace')).toContainText(
    `Remplace le solde repris au 01/01/${annee} (60,25 h)`,
    { timeout: 30_000 },
  );
  // Fermé par la croix : Échap, le curseur sur la liste « Année » (select natif),
  // ne ferme pas la fenêtre sous Chromium (joué le 07/12 sur paie-2026-12-07.1).
  await page.getByRole('dialog').getByRole('button', { name: 'Close' }).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);

  await verifierPageSaine(page, s);
});
