import type { Page, Route } from '@playwright/test';
import { test, expect } from '../helpers/garde';
import { surveiller, verifierPageSaine } from '../helpers/erreurs';
import { API_URL } from '../helpers/env';

// L'écran d'une gestionnaire de paie cliente : rôle rh, pas administratrice
// plateforme, donc « mode paie » (navigation réduite, fiche allégée). Le compte
// QA est administrateur plateforme ; on le fait passer pour une gestionnaire en
// réécrivant la réponse de /api/auth/me. L'écran est le sien, le serveur garde
// les droits du compte QA. Rien n'est écrit : la seule écriture du parcours, la
// création d'un salarié, est interceptée.
//
// Un seul parcours, sur une seule page, comme une vraie session : l'application
// renouvelle sa session au retour sur la fenêtre, et des tests séparés repartant
// de la même session enregistrée se verraient refuser ce renouvellement.

type Acces = Record<string, unknown> | null | undefined;

async function commeUneGestionnaireDePaie(page: Page) {
  await page.route('**/api/auth/me', async (route) => {
    const reponse = await route.fetch();
    const moi = await reponse.json();
    const enRh = (acces: Acces) => (acces ? { ...acces, role: 'rh' } : acces);
    await route.fulfill({
      response: reponse,
      json: {
        ...moi,
        is_platform_admin: false,
        is_super_admin: false,
        role: 'rh',
        active_company: enRh(moi.active_company),
        accessible_companies: (moi.accessible_companies ?? []).map(enRh),
      },
    });
  });
}

/**
 * Une interception qu'on coupe sans la retirer. Retirée par page.unroute, une
 * interception dont un appel est encore en vol échoue quand le test se ferme
 * (« route.fetch: Test ended ») et rend la suite rouge, tests verts (31/10 et
 * 02/11) : page.unrouteAll en fin de test ne la voit plus. Coupée, elle laisse
 * passer les appels et reste enregistrée jusqu'à ce dernier unrouteAll.
 */
async function intercepter(page: Page, url: string | RegExp, gerer: (route: Route) => Promise<void>) {
  let active = true;
  await page.route(url, (route) => (active ? gerer(route) : route.fallback()));
  return () => {
    active = false;
  };
}

/** Toute requête d'écriture vers l'API, hors renouvellement de session. */
function surveillerLesEcritures(page: Page) {
  const ecritures: string[] = [];
  page.on('request', (r) => {
    const url = new URL(r.url());
    if (!url.pathname.startsWith('/api/') || url.pathname.startsWith('/api/auth/')) return;
    // Journal d'écran : diagnostic, pas une écriture métier.
    if (url.pathname.startsWith('/api/client-errors')) return;
    if (!['GET', 'HEAD', 'OPTIONS'].includes(r.method())) ecritures.push(`${r.method()} ${url.pathname}`);
  });
  return ecritures;
}

type Salarie = {
  id: string;
  employment_status?: string | null;
  missing_payroll_fields?: string[] | null;
  statut?: string | null;
  contract_type?: string | null;
};

/** Lecture directe de l'API avec la session de la page. */
async function lireApi<T>(page: Page, chemin: string): Promise<T> {
  const { jeton, societe } = await page.evaluate(() => ({
    jeton: localStorage.getItem('authToken'),
    societe: localStorage.getItem('activeCompanyId'),
  }));
  const reponse = await page.request.get(`${API_URL}${chemin}`, {
    headers: { Authorization: `Bearer ${jeton}`, ...(societe ? { 'X-Active-Company': societe } : {}) },
  });
  expect(reponse.ok(), `lecture de ${chemin.split('?')[0]}`).toBeTruthy();
  return (await reponse.json()) as T;
}

// Sa propre session, ouverte par la page de connexion comme le ferait Gaëlle :
// la session partagée par les autres tests peut avoir été renouvelée (donc
// invalidée) par eux avant ce parcours.
test.use({ storageState: { cookies: [], origins: [] } });

async function seConnecter(page: Page) {
  await page.goto('/login');
  await page.locator('#login-username').fill(process.env.E2E_QA_EMAIL!);
  await page.locator('#login-password').fill(process.env.E2E_QA_PASSWORD!);
  await page.getByRole('button', { name: /se connecter/i }).click();
  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 30_000 });
}

test('le parcours d’une gestionnaire de paie', async ({ page }) => {
  // Coupé sur le site de test depuis le 26/12 (VITE_PAYROLL_FOCUS=off) : seule la
  // navigation réduite ne se joue plus, le reste du parcours vaut pour toute RH.
  const modePaie = process.env.E2E_MODE_PAIE !== 'off';
  test.setTimeout(240_000);
  await commeUneGestionnaireDePaie(page);
  // Chaque chargement repart sans le cache de requêtes que l'application garde
  // 24 h dans le navigateur : les réponses simulées sont bien celles affichées.
  await page.addInitScript(() => localStorage.removeItem('martine-rq-cache-v2'));
  await seConnecter(page);
  await page.route('**/api/client-errors', async (route) => {
    if (route.request().method() !== 'POST') return route.fallback();
    await route.fulfill({ status: 204, body: '' });
  });
  const s = surveiller(page);
  const ecritures = surveillerLesEcritures(page);

  await test.step('la navigation est réduite à la paie', async () => {
    await page.goto('/payroll');
    await expect(page.getByText(/gestion de la paie/i).first()).toBeVisible({ timeout: 30_000 });
    await expect(page.getByText(/platforme admin/i)).toHaveCount(0);
    if (!modePaie) return;
    // Une page hors du périmètre paie renvoie au tableau de bord, et le dit.
    await page.goto('/recruitment');
    await expect(page).toHaveURL((url) => url.pathname === '/', { timeout: 30_000 });
    await expect(page.getByText(/ne fait pas partie du mode paie/i).first()).toBeVisible();
  });

  await test.step('créer un salarié depuis la page Paie', async () => {
    const idNouveau = '00000000-0000-4000-8000-000000000081';
    // Création sans convention : sous convention, la classification se choisit
    // (rien d'office, 03/11) ; ce parcours-là est joué par 07-creation-salarie.
    const couperConventions = await intercepter(page, '**/api/collective-agreements/my-company', async (route) => {
      await route.fulfill({ json: [] });
    });
    const couperValeurs = await intercepter(page, '**/api/employees/valeurs-embauche', async (route) => {
      const reponse = await route.fetch();
      const valeurs = (await reponse.json()) as Record<string, unknown>;
      await route.fulfill({
        response: reponse,
        json: { ...valeurs, collective_agreement_id: null, classification_conventionnelle: null },
      });
    });
    const couperCreation = await intercepter(page, '**/api/employees', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback();
      await route.fulfill({
        status: 201,
        json: {
          id: idNouveau,
          username: 'jeanne.essai',
          first_name: 'Jeanne',
          last_name: 'Essai',
          generated_password: 'Provisoire-QA-8',
          a_completer: ['Numéro de sécurité sociale', 'Coordonnées bancaires (RIB)'],
          planning_mois: ['2026-10'],
          planning_plans: ['Plan QA'],
          acces_application: false,
        },
      });
    });
    const couperListe = await intercepter(page, '**/api/employees/summary**', async (route) => {
      const reponse = await route.fetch();
      const liste = (await reponse.json()) as Array<Record<string, unknown>>;
      await route.fulfill({
        response: reponse,
        json: [
          {
            id: idNouveau,
            first_name: 'Jeanne',
            last_name: 'Essai',
            job_title: 'Opératrice QA',
            employment_status: 'en_onboarding',
            hire_date: '2026-10-01',
            missing_payroll_fields: ['Coordonnées bancaires (RIB)'],
          },
          ...liste.filter((e) => e.id !== idNouveau),
        ],
      });
    });
    await page.goto('/payroll');
    await expect(page.getByText(/gestion de la paie/i).first()).toBeVisible({ timeout: 30_000 });
    await page.getByRole('button', { name: /nouveau collaborateur/i }).click();
    const fenetre = page.getByRole('dialog', { name: /nouveau collaborateur/i });
    await fenetre.getByLabel(/^prénom/i).fill('Jeanne');
    await fenetre.getByLabel(/^nom/i).fill('X');
    await fenetre.getByRole('tab', { name: /contrat/i }).click();
    await fenetre.getByLabel(/date d'entrée/i).fill('2026-10-01');
    await fenetre.getByLabel(/intitulé du poste/i).fill('Opératrice QA');
    await fenetre.getByRole('tab', { name: /rémunération/i }).click();
    await fenetre.getByLabel(/salaire de base mensuel/i).fill('1990.001');
    const enregistrer = fenetre.getByRole('button', { name: /enregistrer le salarié|information à compléter/i });
    await enregistrer.click();
    const reste = page.getByTestId('creation-salarie-reste');
    await expect(reste).toBeVisible();
    await expect(reste.getByText(/nom/i)).toBeVisible();
    await expect(reste.getByText(/Une erreur est survenue/i)).toHaveCount(0);
    await fenetre.getByRole('tab', { name: /collaborateur/i }).click();
    await fenetre.getByLabel(/^nom/i).fill('Essai');
    await page.keyboard.press('Escape');
    const confirmer = page.getByTestId('creation-salarie-confirmer-fermeture');
    await expect(confirmer).toBeVisible();
    await confirmer.getByRole('button', { name: /continuer la saisie/i }).click();
    await expect(fenetre).toBeVisible();
    await enregistrer.click();
    const recap = page.getByTestId('recap-nouveau-salarie');
    await expect(recap.getByText('Fiche créée : Jeanne Essai')).toBeVisible({ timeout: 30_000 });
    await expect(recap.getByText('Coordonnées bancaires (RIB)')).toBeVisible();
    await recap.getByRole('button', { name: 'Fermer' }).click();
    await expect(page.getByText('RIB à compléter').first()).toBeVisible();
    couperCreation();
    couperListe();
    couperConventions();
    couperValeurs();
  });

  const salaries = await test.step('lire la liste paie', () =>
    lireApi<Salarie[]>(page, '/api/employees/summary?status=payroll')
  );

  await test.step('une fiche à compléter se dit sur la paie et sur la fiche', async () => {
    // Comme une embauche du jour : non-cadre, en CDI, sans e-mail, fiche par
    // ailleurs complète.
    const cible = salaries.find(
      (e) =>
        ['actif', 'active', null, undefined].includes(e.employment_status) &&
        (e.statut ?? '').toLowerCase() !== 'cadre' &&
        (e.contract_type ?? '').toUpperCase() === 'CDI' &&
        !(e.missing_payroll_fields ?? []).length
    );
    expect(cible, 'un salarié non-cadre en CDI dans la société du compte QA').toBeTruthy();
    const manque = ['Numéro de sécurité sociale', 'Coordonnées bancaires (RIB)'];
    const aCompleter = <T extends Salarie>(e: T): T =>
      e.id === cible!.id
        ? {
            ...e,
            email: null,
            is_subject_to_residence_permit: false,
            employment_status: 'en_onboarding',
            missing_payroll_fields: manque,
            profile_complete: false,
            payroll_eligible: false,
          }
        : e;
    const resume = '**/api/employees/summary**';
    const fiche = new RegExp(`/api/employees/${cible!.id}(\\?.*)?$`);
    // La fiche réelle, relue telle quelle, sauf un code PCS-ESE hors format :
    // le formulaire refuse d'enregistrer une fiche qui en porte un (la fenêtre
    // reste ouverte, « Enregistrement impossible »). Ce test vérifie le parcours
    // de la gestionnaire, pas la qualité des données de la base partagée.
    const ficheLue = await lireApi<Salarie & { classification_conventionnelle?: Record<string, unknown> | null }>(
      page,
      `/api/employees/${cible!.id}`
    );
    const classification = ficheLue.classification_conventionnelle;
    const ficheReelle =
      classification && typeof classification.pcs === 'string' && !/^\d{3}[a-z]$/.test(classification.pcs)
        ? { ...ficheLue, classification_conventionnelle: { ...classification, pcs: '' } }
        : ficheLue;
    let completee = false;
    // La fiche du salarié, telle qu'une embauche du jour la laisserait ; une
    // fois « complétée », le serveur la rend telle qu'elle est.
    const couperResume = await intercepter(page, resume, async (route) => {
      const reponse = await route.fetch();
      const liste = (await reponse.json()) as Salarie[];
      await route.fulfill({ response: reponse, json: completee ? liste : liste.map(aCompleter) });
    });
    const couperFiche = await intercepter(page, fiche, async (route) => {
      if (route.request().method() === 'PUT') {
        // Enregistrement intercepté : rien n'est écrit, la fiche réelle est rendue.
        completee = true;
      }
      await route.fulfill({ json: completee ? ficheReelle : aCompleter(ficheReelle) });
    });
    await page.goto(`/payroll?employee=${cible!.id}`);
    // Le RIB sert au virement, pas au calcul (01/12/2026) : seul le NIR bloque le bulletin.
    await expect(page.getByText(`Fiche à compléter : ${manque[0]}`, { exact: true }).first()).toBeVisible({
      timeout: 30_000,
    });
    await page.goto(`/employees/${cible!.id}`);
    await expect(page.getByText(/sa paie ne peut pas être générée tant que ces informations manquent/i)).toBeVisible({
      timeout: 30_000,
    });
    // La fenêtre de complément s'ouvre parfois d'elle-même (une fois par
    // session, selon le chargement de la fiche) ; le bouton, lui, est toujours là.
    const complement = page.getByRole('dialog');
    if (!(await complement.isVisible())) {
      await page.getByRole('button', { name: /compléter la fiche/i }).click();
    }
    await expect(complement.getByText(/sécurité sociale/i).first()).toBeVisible();
    await complement.getByRole('button', { name: /enregistrer/i }).click();
    await expect(complement).toHaveCount(0);
    // Retour à la paie par le menu, sans recharger : la fiche n'y bloque plus.
    const lienPaie = page.getByRole('link', { name: 'Bulletins de paie' });
    if (!(await lienPaie.isVisible())) await page.getByRole('button', { name: /Martine Paie/ }).click();
    await lienPaie.click();
    await expect(page.getByText(/gestion de la paie/i).first()).toBeVisible({ timeout: 30_000 });
    // Le menu ouvre la vue « Par mois » : toutes les fiches y sont, seule celle
    // complétée ici ne doit plus bloquer.
    await expect(page.getByText(`Fiche à compléter : ${manque.join(', ')}`)).toHaveCount(0, { timeout: 30_000 });
    couperResume();
    couperFiche();
  });

  await test.step('d’un salarié parti à ses documents de sortie', async () => {
    const parti = salaries.find((e) => e.employment_status === 'parti');
    expect(parti, 'un salarié parti dans la société du compte QA').toBeTruthy();
    await page.goto(`/employees/${parti!.id}`);
    const bandeau = page.getByTestId('dossier-de-depart');
    await expect(bandeau).toBeVisible({ timeout: 30_000 });
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await bandeau.getByRole('link', { name: /ouvrir le dossier de départ/i }).click();
    await expect(page).toHaveURL(/\/employee-exits\?exitId=/);
    const dossier = page.getByRole('dialog');
    await expect(dossier).toBeVisible({ timeout: 30_000 });
    await dossier.getByRole('tab', { name: /documents/i }).click();
    const generer = dossier.getByRole('button', { name: /générer un document/i });
    await expect(generer).toBeVisible();
    // Sans bulletin de sortie, les documents sont grisés et l'écran dit pourquoi.
    if (await generer.isDisabled()) {
      await expect(dossier.getByTestId('documents-sortie-grises')).toHaveText(/bulletin de sortie/i);
    } else {
      await generer.click();
      for (const document of [/certificat de travail/i, /attestation france travail/i, /solde de tout compte/i]) {
        await expect(page.getByRole('menuitem', { name: document })).toBeVisible();
      }
      await page.keyboard.press('Escape');
    }
  });

  // Seules écritures du parcours, interceptées : la création et la fiche complétée.
  expect(ecritures).toEqual(['POST /api/employees', expect.stringMatching(/^PUT \/api\/employees\/[0-9a-f-]+$/)]);
  await verifierPageSaine(page, s);
  // Une liste encore en vol quand le test finit ne doit pas faire échouer la
  // suite (« route.fetch: Test ended ») : toutes les interceptions, coupées ou
  // non, sont encore enregistrées ici (voir intercepter).
  await page.unrouteAll({ behavior: 'ignoreErrors' });
});
