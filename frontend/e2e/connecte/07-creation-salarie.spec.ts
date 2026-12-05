import type { Page } from '@playwright/test';
import { test, expect } from '../helpers/garde';
import { surveiller, verifierPageSaine } from '../helpers/erreurs';

// Parcours d'une gestionnaire de paie qui crée un salarié depuis la page Paie
// avec le seul minimum connu le jour de l'embauche. La création est
// interceptée : aucun salarié n'est créé dans la base partagée.
const SALARIE_ID = '00000000-0000-4000-8000-000000000071';

const VALEURS = {
  statut: 'Non-Cadre',
  contract_type: 'CDI',
  duree_hebdomadaire: 39,
  collective_agreement_id: null,
  classification_conventionnelle: null,
  mutuelle_type_ids_par_statut: { 'Non-Cadre': [], Cadre: [] },
  prevoyance_adhesion: true,
  titres_restaurant_beneficie: false,
};

const CONVENTION_QA = {
  id: 'lien-qa',
  company_id: 'societe-qa',
  collective_agreement_id: 'cc-qa',
  assigned_at: '2026-01-01T00:00:00Z',
  agreement_details: { id: 'cc-qa', name: 'Convention QA', idcc: '9999', is_active: true },
};

/** Les conventions de la société, interceptées : le parcours ne dépend pas du compte de test. */
async function conventionsDeLaSociete(page: Page, conventions: object[]) {
  await page.route('**/api/collective-agreements/my-company', (route) => route.fulfill({ json: conventions }));
}

async function intercepterCreation(page: Page, valeurs: object = VALEURS) {
  const envois: Record<string, unknown>[] = [];
  await page.route('**/api/employees/valeurs-embauche', (route) => route.fulfill({ json: valeurs }));
  await page.route('**/api/employees', async (route) => {
    const request = route.request();
    if (request.method() !== 'POST') return route.fallback();
    const corps = request.postData() ?? '';
    const json = corps.match(/name="data"\r\n\r\n([\s\S]*?)\r\n--/);
    envois.push(json ? JSON.parse(json[1]) : {});
    await route.fulfill({
      status: 201,
      json: {
        id: SALARIE_ID,
        employee_folder_name: 'ESSAI_Jeanne',
        username: 'jeanne.essai',
        first_name: 'Jeanne',
        last_name: 'Essai',
        email: null,
        employment_status: 'en_onboarding',
        generated_password: 'Provisoire-QA-1',
        company_id: '00000000-0000-4000-8000-000000000072',
        warnings: [],
        a_completer: [
          'Numéro de sécurité sociale',
          'Date de naissance',
          'Adresse postale',
          'Coordonnées bancaires (RIB)',
        ],
        planning_mois: ['2026-09', '2026-10', '2026-11', '2026-12'],
        planning_plans: ['Plan QA — 2026'],
        acces_application: false,
      },
    });
  });
  return envois;
}

test.describe('Création d’un salarié depuis la paie', () => {
  // Le cache des requêtes est gardé dans le navigateur (et reporté d'un test à
  // l'autre avec la session) : les valeurs d'embauche et les conventions
  // simulées par un test resservaient au suivant (mutuelle vide, convention
  // « cc-qa » relue pour de vrai). Chaque test part d'un cache vide.
  test.beforeEach(async ({ page }) => {
    await page.addInitScript(() => {
      if (window.top === window) localStorage.removeItem('martine-rq-cache-v2');
    });
  });

  test('sans convention : le minimum suffit, les erreurs mènent au bon onglet, le récapitulatif dit ce qui reste', async ({ page }) => {
    const s = surveiller(page);
    const envois = await intercepterCreation(page);
    await conventionsDeLaSociete(page, []);

    await page.goto('/payroll');
    await expect(page.getByText(/gestion de la paie/i).first()).toBeVisible({ timeout: 30_000 });
    await page.getByRole('button', { name: /nouveau collaborateur/i }).click();

    const fenetre = page.getByRole('dialog', { name: /nouveau collaborateur/i });
    await expect(fenetre.getByText(/seuls le nom, le prénom, le poste/i)).toBeVisible();

    await fenetre.getByLabel(/^prénom/i).fill('Jeanne');
    await fenetre.getByLabel(/^nom/i).fill('Essai');
    await fenetre.getByRole('button', { name: /enregistrer le salarié|informations? à compléter/i }).click();

    // Date d'entrée et poste manquent : on est conduit à l'onglet Contrat.
    await expect(fenetre.getByText("Date d'entrée : Date d'entrée requise.")).toBeVisible();
    await expect(fenetre.getByText('Salaire de base : Salaire requis.')).toBeVisible();
    await expect(fenetre.getByRole('tab', { name: 'Contrat' })).toHaveAttribute('aria-selected', 'true');
    await expect(fenetre.getByLabel(/durée hebdo/i)).toHaveValue('39');

    await fenetre.getByLabel(/date d'entrée/i).fill('2026-09-14');
    await fenetre.getByLabel(/intitulé du poste/i).fill('Préparatrice QA');
    await fenetre.getByRole('button', { name: /enregistrer le salarié|informations? à compléter/i }).click();

    // Reste le salaire : onglet Rémunération.
    await expect(fenetre.getByRole('tab', { name: 'Rémunération' })).toHaveAttribute('aria-selected', 'true');
    await fenetre.getByLabel(/salaire de base mensuel/i).fill('1990');

    // Plus de taux d'impôt saisi à la création (PAS-MANUEL, M19) : il viendra de la DGFiP.
    await fenetre.getByRole('tab', { name: 'Spécificités' }).click();
    await expect(fenetre.getByTestId('pas-sans-saisie')).toBeVisible();
    await expect(fenetre.getByText('Appliquer un taux personnalisé')).toHaveCount(0);
    await fenetre.getByRole('button', { name: /enregistrer le salarié|informations? à compléter/i }).click();

    const recap = page.getByTestId('recap-nouveau-salarie');
    await expect(recap.getByText('Fiche créée : Jeanne Essai')).toBeVisible();
    await expect(recap.getByText(/de septembre à décembre 2026/)).toBeVisible();
    await expect(recap.getByText('Numéro de sécurité sociale')).toBeVisible();
    await expect(recap.getByText('Coordonnées bancaires (RIB)')).toBeVisible();
    await expect(recap.getByText('jeanne.essai')).toBeVisible();
    await expect(recap.getByText(/sans e-mail/i)).toBeVisible();

    expect(envois).toHaveLength(1);
    expect(envois[0]).toMatchObject({
      first_name: 'Jeanne',
      last_name: 'Essai',
      job_title: 'Préparatrice QA',
      hire_date: '2026-09-14',
      salaire_de_base: { valeur: 1990 },
      duree_hebdomadaire: 39,
      email: null,
      nir: null,
      date_naissance: null,
      adresse: null,
      coordonnees_bancaires: null,
    });
    // Sans convention, aucune classification d'office (plus de « C / 6 / 240 »).
    expect(envois[0].classification_conventionnelle).toEqual({});
    // Aucun taux d'impôt envoyé : la grille s'applique jusqu'au retour de la DGFiP.
    expect(envois[0].specificites_paie).not.toHaveProperty('prelevement_a_la_source');

    await recap.getByRole('button', { name: 'Fermer' }).click();
    await expect(recap).toBeHidden();
    await verifierPageSaine(page, s);
  });

  test('avec une convention : la classification se choisit, rien d’office ; la mutuelle de la société suit', async ({ page }) => {
    // Les salariés portent « C / 710 / 710 » (groupe et classe mis d'office
    // autrefois) ; la grille ne connaît que « Non précisé / 700, 710, 720 ».
    const envois = await intercepterCreation(page, {
      ...VALEURS,
      collective_agreement_id: 'cc-qa',
      classification_conventionnelle: { groupe_emploi: 'C', classe_emploi: 710, coefficient: 710 },
      mutuelle_type_ids_par_statut: { 'Non-Cadre': ['mutuelle-non-cadre'], Cadre: ['mutuelle-cadre'] },
    });
    await conventionsDeLaSociete(page, [CONVENTION_QA]);
    await page.route('**/api/collective-agreements/catalog/cc-qa/classifications', (route) =>
      route.fulfill({
        json: [700, 710, 720].map((coefficient) => ({ groupe_emploi: 'Non précisé', classe_emploi: 0, coefficient })),
      })
    );

    await page.goto('/payroll');
    await expect(page.getByText(/gestion de la paie/i).first()).toBeVisible({ timeout: 30_000 });
    await page.getByRole('button', { name: /nouveau collaborateur/i }).click();
    const fenetre = page.getByRole('dialog', { name: /nouveau collaborateur/i });
    await expect(fenetre.getByText(/reprennent celles de vos salariés/i)).toBeVisible();

    await fenetre.getByLabel(/^prénom/i).fill('Jeanne');
    await fenetre.getByLabel(/^nom/i).fill('Essai');
    await fenetre.getByRole('tab', { name: 'Contrat' }).click();
    await fenetre.getByLabel(/date d'entrée/i).fill('2026-09-14');
    await fenetre.getByLabel(/intitulé du poste/i).fill('Responsable QA');
    // Passage cadre : la mutuelle de la société suit la catégorie.
    await fenetre.getByRole('combobox').filter({ hasText: 'Non-Cadre' }).click();
    await page.getByRole('option', { name: 'Cadre', exact: true }).click();
    // Cadre : forfait jours coché d'office ; plus d'heures à saisir (FJ-CREA, M18).
    await expect(fenetre.getByTestId('duree-forfait-jours')).toBeVisible();
    await expect(fenetre.getByLabel(/durée hebdo/i)).toHaveCount(0);

    await fenetre.getByRole('tab', { name: 'Rémunération' }).click();
    // Rien de choisi d'office : la liste attend le choix de la RH.
    const classification = fenetre.getByRole('combobox').filter({ hasText: 'Choisir une classification' });
    await expect(classification).toBeVisible();
    await fenetre.getByLabel(/salaire de base mensuel/i).fill('3200');
    await fenetre.getByRole('button', { name: /enregistrer le salarié|informations? à compléter/i }).click();

    // Sans classification, rien ne part : la RH est gardée sur l'onglet Rémunération.
    await expect(fenetre.getByText('Classification conventionnelle requise.').first()).toBeVisible();
    await expect(fenetre.getByRole('tab', { name: 'Rémunération' })).toHaveAttribute('aria-selected', 'true');
    expect(envois).toHaveLength(0);

    // Le groupe « C » et la classe recopiée ne sont plus proposés : « Coeff. 710 » seul.
    await classification.click();
    await expect(page.getByRole('option', { name: /Groupe C/ })).toHaveCount(0);
    await page.getByRole('option', { name: 'Coeff. 710', exact: true }).click();
    await fenetre.getByRole('button', { name: /enregistrer le salarié|informations? à compléter/i }).click();

    await expect(page.getByTestId('recap-nouveau-salarie')).toBeVisible();
    expect(envois[0]).toMatchObject({
      statut: 'Cadre',
      // Au forfait jours, la durée technique part sans être montrée (39 h proposées par la société).
      is_forfait_jour: true,
      duree_hebdomadaire: 35,
      collective_agreement_id: 'cc-qa',
      classification_conventionnelle: { groupe_emploi: 'Non précisé', classe_emploi: 0, coefficient: 710 },
      specificites_paie: { mutuelle: { mutuelle_type_ids: ['mutuelle-cadre'] }, prevoyance: { adhesion: true } },
    });
  });
});
