import { surveiller, verifierPageSaine } from '../helpers/erreurs';
import { ecrireDans, expect, lireDans, test } from '../helpers/societeDeTest';

/*
 * Retour du 03/12/2026 : un modèle de planning assigné à un salarié doit valoir
 * tous les mois, sans le réassigner. Joué pour de vrai dans une société de test
 * créée, puis réinitialisée et supprimée par la fixture `societeDeTest`.
 *
 * Planning des salariés : un salarié coché, « Appliquer modèle », « Ce mois et
 * tous les suivants ». Le mois et les suivants portent le modèle jusqu'à la fin
 * de l'année d'après ; le plan créé n'a pas de date de fin.
 */

type Calendrier = { calendrier_prevu: { jour: number; type: string; heures_prevues: number }[] };
type Plan = { name: string; end_date: string | null; scope_ref: { employee_ids?: string[] } };

test('société de test : assigner un modèle de semaine sans date de fin', async ({
  page,
  societeDeTest: societe,
}, testInfo) => {
  test.setTimeout(300_000);
  const maintenant = new Date(await page.evaluate(() => new Date().toISOString()));
  const annee = maintenant.getFullYear();

  const salarie = await ecrireDans<{ id: string }>(page, societe, 'POST', '/api/employees', {
    multipart: {
      data: JSON.stringify({
        first_name: 'Camille',
        last_name: 'PERMANENT',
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
  await ecrireDans(page, societe, 'POST', '/api/modulation/week-templates', {
    json: {
      name: 'Accord 7 h par jour',
      weekly_hours: 35,
      day_configs: [1, 2, 3, 4, 5, 6, 7].map((day) => ({
        day,
        type: day <= 5 ? 'travail' : 'weekend',
        hours: day <= 5 ? 7 : 0,
      })),
    },
  });

  // Un jour d'activité partielle déjà posé dans la suite : il doit y rester.
  // Enregistré comme à l'écran : avec la révision lue juste avant.
  const { revision } = await lireDans<{ revision: string | null }>(
    page,
    societe,
    `/api/employees/${salarie.id}/calendar-snapshot?year=${annee + 1}&month=2`,
  );
  await ecrireDans(page, societe, 'POST', `/api/employees/${salarie.id}/calendar-save`, {
    json: {
      year: annee + 1,
      month: 2,
      expected_revision: revision,
      calendrier_prevu: [{ jour: 10, type: 'activite_partielle', heures_prevues: 0 }],
    },
  });

  const s = surveiller(page);
  await page.goto('/schedules');
  await page.getByRole('checkbox', { name: /Sélectionner PERMANENT/ }).first().click({ timeout: 60_000 });
  await page.getByRole('button', { name: 'Appliquer modèle' }).click();
  const fenetre = page.getByRole('dialog', { name: 'Appliquer un modèle de semaine' });
  await expect(fenetre).toBeVisible();
  await fenetre.getByRole('combobox').first().click();
  await page.getByRole('option', { name: 'Ce mois et tous les suivants' }).click();
  // Sans modèle de la bibliothèque, rien ne part.
  await expect(fenetre.getByTestId('modele-permanent')).toContainText('Choisissez un modèle');
  await expect(fenetre.getByRole('button', { name: 'Appliquer chaque mois' })).toBeDisabled();
  await fenetre.getByRole('button', { name: 'Accord 7 h par jour' }).click();
  await expect(fenetre.getByTestId('modele-permanent')).toContainText('suivent ce modèle chaque mois');
  await page.screenshot({ path: testInfo.outputPath('modele-permanent.png') });
  await fenetre.getByRole('button', { name: 'Appliquer chaque mois' }).click();
  await expect(fenetre).toBeHidden({ timeout: 90_000 });
  await expect(page.getByText('Modèle assigné, sans fin').first()).toBeVisible();

  const prevu = async (a: number, m: number) =>
    (await lireDans<Calendrier>(page, societe, `/api/employees/${salarie.id}/planned-calendar?year=${a}&month=${m}`))
      .calendrier_prevu;
  for (const [a, m] of [
    [annee, maintenant.getMonth() + 1],
    [annee + 1, 2],
    [annee + 1, 12],
  ]) {
    const travailles = (await prevu(a, m)).filter((j) => j.type === 'travail');
    expect(travailles.length, `jours travaillés de ${m}/${a}`).toBeGreaterThan(15);
    expect(new Set(travailles.map((j) => j.heures_prevues)), `heures de ${m}/${a}`).toEqual(new Set([7]));
  }
  const fevrier = await prevu(annee + 1, 2);
  expect(fevrier.find((j) => j.jour === 10)?.type).toBe('activite_partielle');
  const plans = await lireDans<Plan[]>(page, societe, '/api/schedules/plans');
  expect(plans.map((p) => [p.end_date, p.scope_ref.employee_ids])).toEqual([[null, [salarie.id]]]);

  await verifierPageSaine(page, s);
});
