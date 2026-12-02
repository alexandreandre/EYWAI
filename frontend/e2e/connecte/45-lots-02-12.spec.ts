import type { Locator, Page, Route } from '@playwright/test';
import { test, expect } from '../helpers/garde';
import { surveiller, verifierPageSaine } from '../helpers/erreurs';
import { API_URL } from '../helpers/env';

/**
 * Lots du 02/12/2026 (paie-2026-12-02.3), rejoués sur le site de test :
 * 1. « Récupération (compteur) » posée depuis le calendrier commun (vue Planning
 *    et tiroir), une seule fois par jour ; congé en jours isolés signalé ; un
 *    salarié aux heures, puis un au forfait jours.
 * 2. Rappel « prime à saisir » tu quand une règle automatique porte la prime ;
 *    onglet « Primes » vide qui dit quand les primes automatiques s'écrivent.
 * 3. Avances : « Modifier », « Annuler l'avance », filtre « Annulées ou refusées ».
 *
 * La base est la vraie paie de clients : rien n'est écrit. Chaque écriture
 * attendue est interceptée, son corps vérifié, puis répondue à la main avec la
 * marque `x-qa-simulee` ; toute réponse d'écriture sans cette marque serait
 * venue du serveur, et fait échouer le test. Les autres écritures sont bloquées
 * par la garde. Aucune donnée nominative ici : tout est trouvé par l'API.
 */

const MARQUE = 'x-qa-simulee';
const ECRITURES = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);
const MOIS = [
  'janvier', 'février', 'mars', 'avril', 'mai', 'juin',
  'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre',
];

type Salarie = {
  id: string;
  first_name: string;
  last_name: string;
  nom_usage?: string | null;
  statut?: string | null;
  contract_type?: string | null;
  employment_status?: string | null;
  is_forfait_jour?: boolean | null;
};

async function entetes(page: Page) {
  const { jeton, societe } = await page.evaluate(() => ({
    jeton: localStorage.getItem('authToken'),
    societe: localStorage.getItem('activeCompanyId'),
  }));
  return { Authorization: `Bearer ${jeton}`, ...(societe ? { 'X-Active-Company': societe } : {}) };
}

/** Lecture seule de l'API, avec la session et la société actives de la page. */
async function lire<T>(page: Page, chemin: string): Promise<T> {
  const r = await page.request.get(`${API_URL}${chemin}`, { headers: await entetes(page) });
  expect(r.ok(), `GET ${chemin.split('?')[0]}`).toBeTruthy();
  return (await r.json()) as T;
}

/**
 * Page légère de l'origine de l'application (fichier statique) : la session s'y
 * lit, la société active s'y change sans qu'aucun écran ne tourne. Changer de
 * société sous un écran ouvert lui fait relire ses salariés avec la mauvaise
 * société (404 en console).
 */
const PAGE_LEGERE = '/robots.txt';

/** Les sociétés du compte QA (identifiants). */
async function societesDuCompte(page: Page): Promise<string[]> {
  await page.goto(PAGE_LEGERE);
  const liste = await lire<{ company_id: string }[]>(page, '/api/users/my-companies');
  return liste.map((c) => c.company_id);
}

/** Lecture seule pour une société donnée ; `null` si refusée. */
async function lireChez<T>(page: Page, societe: string, chemin: string): Promise<T | null> {
  const { Authorization } = await entetes(page);
  const r = await page.request.get(`${API_URL}${chemin}`, {
    headers: { Authorization, 'X-Active-Company': societe },
    failOnStatusCode: false,
  });
  return r.ok() ? ((await r.json()) as T) : null;
}

/** La société active de l'application (avant la navigation suivante). */
async function activer(page: Page, societe: string) {
  if (new URL(page.url()).pathname !== PAGE_LEGERE) await page.goto(PAGE_LEGERE);
  await page.evaluate((id) => {
    localStorage.setItem('activeCompanyId', id);
    localStorage.removeItem('martine-rq-cache-v2');
  }, societe);
  console.log(`[société] ${societe}`);
}

const estAlternant = (e: Salarie) => /apprenti|professionnalisation/i.test(e.contract_type ?? '');

/**
 * Preuve qu'aucune écriture n'est partie : toutes les écritures vers l'API (hors
 * session) vues par le navigateur, et celles dont la réponse ne porte pas la
 * marque de la simulation (donc venue du serveur).
 */
function preuveDesEcritures(page: Page) {
  const vues: string[] = [];
  const venuesDuServeur: string[] = [];
  const concernee = (methode: string, url: string) => {
    if (!ECRITURES.has(methode)) return null;
    const { pathname } = new URL(url);
    return pathname.startsWith('/api/') && !pathname.startsWith('/api/auth/') ? pathname : null;
  };
  page.on('request', (req) => {
    const chemin = concernee(req.method(), req.url());
    if (chemin) vues.push(`${req.method()} ${chemin}`);
  });
  page.on('response', (rep) => {
    const chemin = concernee(rep.request().method(), rep.url());
    if (chemin && rep.headers()[MARQUE] !== '1') venuesDuServeur.push(`${rep.request().method()} ${chemin} → ${rep.status()}`);
  });
  return { vues, venuesDuServeur };
}

/** Réponse simulée d'une écriture, marquée. */
async function simuler(route: Route, json: unknown, status = 200) {
  await route.fulfill({ status, json, headers: { [MARQUE]: '1' } });
}

/** Le journal d'erreurs d'écran ne part pas non plus. */
async function simulerJournalErreurs(page: Page) {
  await page.route('**/api/client-errors', async (route) => {
    if (route.request().method() !== 'POST') return route.fallback();
    await route.fulfill({ status: 204, body: '', headers: { [MARQUE]: '1' } });
  });
}

function echapper(texte: string): string {
  return texte.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

const deux = (n: number) => String(n).padStart(2, '0');
const nomAffiche = (e: Salarie) => `${e.first_name ?? ''} ${e.nom_usage?.trim() || e.last_name || ''}`.trim();

async function afficherMois(popover: Locator, mois: number, annee: number) {
  const cible = `${MOIS[mois - 1]} ${annee}`;
  for (let i = 0; i < 24; i += 1) {
    if (await popover.getByRole('grid', { name: cible }).isVisible()) return;
    const premier = await popover
      .getByRole('grid')
      .first()
      .evaluate((g) => document.getElementById(g.getAttribute('aria-labelledby') ?? '')?.textContent ?? '');
    const [nom, an] = premier.trim().split(' ');
    const ecart = (annee - Number(an)) * 12 + (mois - 1 - MOIS.indexOf(nom));
    await popover.getByRole('button', { name: ecart > 0 ? 'Go to next month' : 'Go to previous month' }).click();
  }
  throw new Error(`le calendrier n'affiche pas ${cible}`);
}

function jourDuSelecteur(popover: Locator, mois: number, annee: number, numero: number): Locator {
  return popover
    .getByRole('grid', { name: `${MOIS[mois - 1]} ${annee}` })
    .getByRole('gridcell', { name: String(numero), exact: true })
    .and(popover.locator(':not(.day-outside)'));
}

/**
 * Vue Planning ouverte : le premier candidat qui a deux jours travaillés dans la
 * semaine affichée, sans récupération à la journée (en attente ou validée) ; un
 * salarié en arrêt toute la semaine n'en a pas.
 */
async function salarieADeuxJoursTravailles(
  page: Page,
  candidats: Salarie[],
  annee: number,
  mois: number,
): Promise<{ salarie: Salarie; jours: number[] } | null> {
  const recherche = page.getByPlaceholder('Rechercher nom, prénom, poste…');
  for (const candidat of candidats) {
    const absences = await lire<
      { type: string; status: string; selected_days?: string[]; heures_par_jour?: Record<string, number> | null }[]
    >(page, `/api/absences/employees/${candidat.id}`);
    const dejaPris = new Set(
      absences
        .filter((a) => a.type === 'recuperation_modulation' && (a.status === 'validated' || a.status === 'pending'))
        .flatMap((a) => a.selected_days ?? [])
        .map((d) => String(d).slice(0, 10)),
    );
    await recherche.fill(candidat.nom_usage?.trim() || candidat.last_name);
    const cases = page.getByRole('button', {
      name: new RegExp(`^Éditer le \\d+ pour ${echapper(nomAffiche(candidat))}$`),
    });
    if (!(await cases.first().waitFor({ timeout: 30_000 }).then(() => true).catch(() => false))) continue;
    const jours: number[] = [];
    for (const c of await cases.all()) {
      const n = Number(((await c.getAttribute('aria-label')) ?? '').match(/^Éditer le (\d+) /)?.[1]);
      const texte = await c.innerText();
      if (/travail/i.test(texte) && !/hors contrat/i.test(texte) && !dejaPris.has(`${annee}-${deux(mois)}-${deux(n)}`)) {
        jours.push(n);
      }
    }
    if (jours.length > 1) return { salarie: candidat, jours };
  }
  return null;
}

test('lot 1 — récupération au calendrier commun : heures (pose, jours isolés, deuxième pose refusée), puis forfait jours', async ({ page }) => {
  test.setTimeout(360_000);
  await page.addInitScript(() => {
    if (window.top === window) localStorage.removeItem('martine-rq-cache-v2');
  });
  const preuve = preuveDesEcritures(page);
  await simulerJournalErreurs(page);
  const s = surveiller(page);

  // Une société au compteur de récupération, avec des salariés actifs aux heures
  // (ligne « Récupération / modulation » dans leurs soldes) et un au forfait jours.
  const candidats: Salarie[] = [];
  let forfait: Salarie | undefined;
  for (const id of await societesDuCompte(page)) {
    const reglage = await lireChez<{ hour_account_enabled?: boolean }>(page, id, '/api/modulation/settings');
    if (!reglage?.hour_account_enabled) continue;
    const salaries = (await lireChez<Salarie[]>(page, id, '/api/employees')) ?? [];
    const fj = salaries.find((x) => x.is_forfait_jour && x.employment_status === 'actif');
    if (!fj) continue;
    for (const e of salaries.filter((x) => !x.is_forfait_jour && x.employment_status === 'actif').slice(0, 12)) {
      const soldes = await lireChez<{ balances: { type: string }[] }>(page, id, `/api/absences/employees/${e.id}/balances`);
      if (soldes?.balances.some((b) => b.type === 'Récupération / modulation')) candidats.push(e);
    }
    if (candidats.length > 0) {
      forfait = fj;
      await activer(page, id);
      break;
    }
  }
  expect(candidats.length, 'un salarié aux heures, actif, avec un compteur de récupération').toBeGreaterThan(0);
  expect(forfait, 'un salarié au forfait jours, actif, dans la même société').toBeTruthy();

  // La pose : interceptée, comptée, répondue à la main ; la relecture des
  // absences du salarié y ajoute la récupération simulée.
  const posees: { employee_id: string; type: string; selected_days?: string[] }[] = [];
  await page.route('**/api/absences/requests', async (route) => {
    if (route.request().method() !== 'POST') return route.fallback();
    const corps = route.request().postDataJSON();
    posees.push(corps);
    await simuler(route, { id: `qa-simulee-${posees.length}`, status: 'validated', ...corps }, 201);
  });
  await page.route(/\/api\/absences\/employees\/[^/?]+(\?.*)?$/, async (route) => {
    if (route.request().method() !== 'GET') return route.fallback();
    const id = new URL(route.request().url()).pathname.split('/').pop();
    const reponse = await route.fetch();
    const reelles = await reponse.json().catch(() => null);
    if (!Array.isArray(reelles)) return route.fulfill({ response: reponse });
    const simulees = posees
      .filter((p) => p.employee_id === id)
      .map((p, i) => ({
        id: `qa-simulee-${i + 1}`,
        employee_id: id,
        type: p.type,
        status: 'validated',
        selected_days: p.selected_days ?? [],
        heures_par_jour: null,
      }));
    await route.fulfill({ response: reponse, json: [...reelles, ...simulees] });
  });

  await page.goto('/schedules');
  await expect(page.getByTestId('grille-planning')).toBeVisible({ timeout: 90_000 });
  await expect(page).toHaveURL(/[?&]month=\d{4}-\d{2}/);
  const [annee, mois] = (new URL(page.url()).searchParams.get('month') ?? '').split('-').map(Number);

  const recherche = page.getByPlaceholder('Rechercher nom, prénom, poste…');
  const trouve = await salarieADeuxJoursTravailles(page, candidats, annee, mois);
  expect(trouve, 'un salarié aux heures avec deux jours travaillés dans la semaine affichée').toBeTruthy();
  const heures = trouve!.salarie;
  const [jour, autre] = trouve!.jours;
  const iso = `${annee}-${deux(mois)}-${deux(jour)}`;
  const caseDuJour = page.getByRole('button', { name: `Éditer le ${jour} pour ${nomAffiche(heures)}`, exact: true });

  // --- Pose depuis la saisie du jour de la vue Planning
  await caseDuJour.click();
  const choixRecup = page.getByTestId('choisir-recuperation-jour');
  await expect(choixRecup).toBeEnabled({ timeout: 20_000 });
  await choixRecup.click();
  const fenetre = page.getByRole('dialog', { name: 'Nouveau congé' });
  await expect(fenetre).toBeVisible();
  await expect(fenetre.locator('#absence-type')).toContainText('Récupération / modulation');
  const selecteur = fenetre.getByRole('button', { name: '1 jour sélectionné' });
  await expect(selecteur).toBeVisible();

  // --- Congé en jours isolés : un jour coché à 10 jours d'écart, l'avertissement sort.
  const loin = jour <= 15 ? jour + 10 : jour - 10;
  await selecteur.click();
  const popover = page.locator('[data-radix-popper-content-wrapper]').filter({ has: page.getByRole('grid') });
  await afficherMois(popover, mois, annee);
  await jourDuSelecteur(popover, mois, annee, loin).click();
  const [premier, dernier] = [Math.min(jour, loin), Math.max(jour, loin)];
  await expect(fenetre.getByTestId('avertissement-jours-isoles')).toHaveText(
    `Vous avez choisi 2 jours séparés (${deux(premier)}/${deux(mois)} et ${deux(dernier)}/${deux(mois)}), ` +
      'pas la période entre les deux. Pour une période, cochez chaque jour.',
  );
  // Le jour lointain décoché : plus d'avertissement, la pose reste sur un jour.
  await jourDuSelecteur(popover, mois, annee, loin).click();
  await expect(fenetre.getByTestId('avertissement-jours-isoles')).toHaveCount(0);
  await fenetre.getByRole('button', { name: '1 jour sélectionné' }).click();
  await expect(popover).toHaveCount(0);

  await fenetre.getByRole('button', { name: 'Enregistrer le congé' }).click();
  await expect.poll(() => posees.length).toBe(1);
  expect(posees[0]).toMatchObject({
    employee_id: heures.id,
    type: 'recuperation_modulation',
    selected_days: [iso],
  });
  await expect(page.getByText('Le congé a été enregistré et validé.').first()).toBeVisible();
  await expect(fenetre).toBeHidden();

  // --- Deuxième pose du même jour : refusée, avec sa raison.
  await caseDuJour.click();
  await expect(page.getByTestId('choisir-recuperation-jour')).toBeDisabled({ timeout: 20_000 });
  await expect(page.getByTestId('recuperation-indisponible')).toHaveText('Récupération déjà posée ce jour.');
  await page.keyboard.press('Escape');

  // --- Même garde dans le tiroir du calendrier commun.
  await page.getByRole('button', { name: 'Ouvrir le calendrier complet' }).first().click();
  const tiroir = page.getByRole('dialog', { name: new RegExp(`^Calendrier — ${echapper(nomAffiche(heures))}`) });
  await expect(tiroir).toBeVisible({ timeout: 30_000 });
  const bouton = tiroir.getByTestId('poser-recuperation');
  await expect(bouton).toBeVisible({ timeout: 30_000 });
  await tiroir.getByRole('checkbox', { name: `Sélectionner le jour ${jour}`, exact: true }).click();
  await expect(bouton).toBeDisabled();
  await expect(tiroir.getByTestId('poser-recuperation-enveloppe')).toHaveAttribute('title', 'Récupération déjà posée ce jour.');
  // Avec un autre jour travaillé : la pose retire le jour déjà pris et le dit.
  await tiroir.getByRole('checkbox', { name: `Sélectionner le jour ${autre}`, exact: true }).click();
  await expect(bouton).toBeEnabled();
  await bouton.click();
  const fenetre2 = page.getByRole('dialog', { name: 'Nouveau congé' });
  await expect(fenetre2.getByTestId('jours-deja-pris-retires')).toHaveText(
    `1 jour déjà en récupération retiré de la sélection (${deux(jour)}/${deux(mois)}).`,
  );
  await expect(fenetre2.getByRole('button', { name: '1 jour sélectionné' })).toBeVisible();
  await fenetre2.getByRole('button', { name: 'Annuler', exact: true }).click();
  await expect(fenetre2).toBeHidden();
  expect(posees, 'rien de posé depuis le tiroir').toHaveLength(1);
  await page.keyboard.press('Escape');
  await expect(tiroir).toBeHidden();

  // --- Forfait jours : ni choix dans la saisie du jour, ni bouton dans le tiroir.
  await recherche.fill(forfait!.nom_usage?.trim() || forfait!.last_name);
  const casesForfait = page.getByRole('button', {
    name: new RegExp(`^Éditer le \\d+ pour ${echapper(nomAffiche(forfait!))}$`),
  });
  await expect(casesForfait.first()).toBeVisible({ timeout: 30_000 });
  await casesForfait.first().click();
  const editeur = page.locator('[data-radix-popper-content-wrapper]').filter({ hasText: nomAffiche(forfait!) });
  await expect(editeur).toBeVisible();
  const choixForfait = (await editeur.getByRole('button').allInnerTexts()).map((t) => t.replace(/\s+/g, ' ').trim());
  console.log(`[lot 1] forfait jours, saisie du jour : ${JSON.stringify(choixForfait)}`);
  await expect(page.getByTestId('choisir-recuperation-jour')).toHaveCount(0);
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: 'Ouvrir le calendrier complet' }).first().click();
  const tiroirForfait = page.getByRole('dialog', { name: new RegExp(`^Calendrier — ${echapper(nomAffiche(forfait!))}`) });
  await expect(tiroirForfait.getByText('Cadre forfait jours')).toBeVisible({ timeout: 30_000 });
  await expect(tiroirForfait.getByRole('checkbox', { name: /^Sélectionner le jour \d+$/ }).first()).toBeVisible();
  await expect(tiroirForfait.getByTestId('poser-recuperation')).toHaveCount(0);
  await page.keyboard.press('Escape');

  await verifierPageSaine(page, s);
  expect(preuve.vues.filter((v) => !v.startsWith('POST /api/client-errors'))).toEqual(['POST /api/absences/requests']);
  expect(preuve.venuesDuServeur, 'écritures répondues par le serveur').toEqual([]);
});

test('lot 2 — prime de présence : rappel tu sous la règle d’assiduité ; « Primes » vide expliqué', async ({ page }) => {
  test.setTimeout(300_000);
  await page.addInitScript(() => {
    if (window.top === window) localStorage.removeItem('martine-rq-cache-v2');
  });
  const preuve = preuveDesEcritures(page);
  await simulerJournalErreurs(page);
  const s = surveiller(page);

  type Anomalie = { type: string; employee_id: string; message?: string | null };
  type Regle = { label: string; enabled: boolean; generation_mode: string; sort_order?: number; conditions?: Record<string, unknown> };

  // --- Une société dont Martine a une règle automatique d'assiduité (variables
  // préparées avant le bulletin) et pas de règle « présence » : la « Prime de
  // présence » de l'ancien logiciel n'y est reconnue que par le synonyme. Un
  // salarié visé par la règle, payé de cette prime sur son dernier bulletin repris.
  const ids = await societesDuCompte(page);
  let couvert: Salarie | undefined;
  let repris: { year: number; month: number } | undefined;
  for (const id of ids) {
    const regles = (await lireChez<Regle[]>(page, id, '/api/payroll-variables/rules')) ?? [];
    const assiduite = regles.find((r) => r.enabled && r.generation_mode === 'auto' && /assiduit/i.test(r.label));
    if (!assiduite || regles.some((r) => r.enabled && /pr[ée]sence/i.test(r.label))) continue;
    const reglage = await lireChez<{ auto_generate_payroll_variables_before_payslip?: boolean }>(page, id, '/api/planning/settings');
    if (!reglage?.auto_generate_payroll_variables_before_payslip) continue;
    const c = assiduite.conditions ?? {};
    const vises = (c.employee_ids as string[] | undefined) ?? null;
    const salaries = (await lireChez<Salarie[]>(page, id, '/api/employees')) ?? [];
    for (const e of salaries) {
      if (e.employment_status !== 'actif') continue;
      if ((c.exclure_cadres && e.statut === 'Cadre') || (c.exclure_forfait_jours && e.is_forfait_jour)) continue;
      if ((c.exclure_alternants && estAlternant(e)) || (vises && !vises.includes(e.id))) continue;
      const bulletins = (await lireChez<{ id: string; year: number; month: number; origine?: string }[]>(
        page, id, `/api/employees/${e.id}/payslips`,
      )) ?? [];
      const dernier = bulletins
        .filter((b) => b.origine === 'importe')
        .sort((a, b) => b.year * 12 + b.month - (a.year * 12 + a.month))[0];
      if (!dernier) continue;
      const detail = await lireChez<{ payslip_data?: { calcul_du_brut?: { libelle?: string }[] } }>(
        page, id, `/api/payslips/${dernier.id}`,
      );
      if ((detail?.payslip_data?.calcul_du_brut ?? []).some((l) => /pr[ée]sence/i.test(l?.libelle ?? ''))) {
        [couvert, repris] = [e, dernier];
        break;
      }
    }
    if (couvert) {
      await activer(page, id);
      break;
    }
  }
  expect(couvert, 'un salarié couvert par la règle d’assiduité, payé d’une prime de présence par l’ancien logiciel').toBeTruthy();

  // Revue avant paie : le mois qui suit le dernier mois repris (paie lancée ou
  // non) et le troisième (pas lancée : seule la règle porte la prime).
  const apres = (n: number) => {
    const r = repris!.year * 12 + repris!.month - 1 + n;
    return { year: Math.floor(r / 12), month: (r % 12) + 1 };
  };
  for (const { year, month } of [apres(1), apres(3)]) {
    const { anomalies } = await lire<{ anomalies: Anomalie[] }>(page, `/api/payroll/preflight-anomalies?year=${year}&month=${month}`);
    const rappels = anomalies.filter((a) => a.type === 'prime_a_saisir');
    expect(rappels.filter((a) => a.employee_id === couvert!.id), `aucun rappel pour le salarié couvert (${month}/${year})`).toEqual([]);
    expect(rappels.filter((a) => /pr[ée]sence|assiduit/i.test(a.message ?? '')), `aucun rappel présence/assiduité (${month}/${year})`).toEqual([]);
    console.log(`[lot 2] rappels « prime à saisir » ${month}/${year} : ${rappels.length}`);
  }

  // À l'écran : « Lancer la paie » du mois qui suit la reprise, anomalies dépliées.
  await page.goto('/payroll/generate');
  const lancer = page.getByRole('dialog').first();
  await page.locator('#month-select').click({ timeout: 45_000 });
  await page.getByRole('option', { name: new RegExp(`${MOIS[apres(1).month - 1]} ${apres(1).year}`, 'i') }).click();
  const bandeau = lancer.getByText(/anomalies? détectées?/).first();
  await expect(bandeau).toBeVisible({ timeout: 90_000 });
  await bandeau.click();
  const lignes = lancer.getByRole('listitem');
  await expect(lignes.first()).toBeVisible();
  const rappelsEcran = lignes.filter({ hasText: 'Prime à saisir' });
  console.log(`[lot 2] « Prime à saisir » à l'écran (${apres(1).month}/${apres(1).year}) : ${await rappelsEcran.count()}`);
  await expect(rappelsEcran.filter({ hasText: /pr[ée]sence|assiduit/i })).toHaveCount(0);
  await expect(rappelsEcran.filter({ hasText: couvert!.last_name })).toHaveCount(0);
  await page.keyboard.press('Escape');

  // --- Onglet « Primes » vide : une société aux primes automatiques (plusieurs
  // règles, variables préparées avant le bulletin), octobre 2026 sans saisie.
  let noms: string[] = [];
  for (const id of ids) {
    const regles = (await lireChez<Regle[]>(page, id, '/api/payroll-variables/rules')) ?? [];
    const auto = [
      ...new Set(
        regles
          .filter((r) => r.enabled && r.generation_mode === 'auto' && (r.label ?? '').trim())
          .sort((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0))
          .map((r) => r.label.trim()),
      ),
    ];
    if (auto.length < 2) continue;
    const reglage = await lireChez<{ auto_generate_payroll_variables_before_payslip?: boolean }>(page, id, '/api/planning/settings');
    if (!reglage?.auto_generate_payroll_variables_before_payslip) continue;
    const saisies = await lireChez<unknown[]>(page, id, '/api/monthly-inputs?year=2026&month=10');
    if (!saisies || saisies.length > 0) continue;
    noms = auto;
    await activer(page, id);
    break;
  }
  expect(noms.length, 'une société aux primes automatiques, octobre 2026 sans saisie').toBeGreaterThan(1);

  await page.goto('/saisies?month=2026-10');
  const cellule = page.getByRole('cell', { name: /^Aucune saisie enregistrée pour/ });
  await expect(cellule).toBeVisible({ timeout: 60_000 });
  const boutonPreparer = await page.getByRole('button', { name: /Préparer variables du mois/ }).isVisible();
  const liste =
    noms.length > 3 ? `${noms.slice(0, 3).join(', ')}…` : `${noms.slice(0, -1).join(', ')} et ${noms[noms.length - 1]}`;
  const attendu =
    'Aucune saisie enregistrée pour octobre 2026. ' +
    `Les primes automatiques (${liste}) s'écrivent quand vous lancez le bulletin du mois` +
    (boutonPreparer ? ', ou avec « Préparer variables du mois »' : '') +
    ". Lancez la paie d'octobre pour les voir ici.";
  await expect(cellule).toHaveText(attendu);
  console.log(`[lot 2] onglet vide (mode paie : ${!boutonPreparer}) : ${attendu}`);

  // L'écran d'une gestionnaire de paie (mode paie, comme 08-mode-paie) : le
  // bouton « Préparer variables du mois » n'y est pas, la phrase ne le cite pas.
  type Acces = Record<string, unknown> | null | undefined;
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
  await page.goto('/saisies?month=2026-10');
  await expect(cellule).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole('button', { name: /Préparer variables du mois/ })).toHaveCount(0);
  await expect(cellule).toHaveText(
    'Aucune saisie enregistrée pour octobre 2026. ' +
      `Les primes automatiques (${liste}) s'écrivent quand vous lancez le bulletin du mois. ` +
      "Lancez la paie d'octobre pour les voir ici.",
  );

  await verifierPageSaine(page, s);
  expect(preuve.vues.filter((v) => !v.startsWith('POST /api/client-errors'))).toEqual([]);
  expect(preuve.venuesDuServeur, 'écritures répondues par le serveur').toEqual([]);
});

test('lot 3 — avances : « Modifier » tapé au clavier, « Annuler l’avance » avec motif, filtres', async ({ page }) => {
  test.setTimeout(300_000);
  await page.addInitScript(() => {
    if (window.top === window) localStorage.removeItem('martine-rq-cache-v2');
  });
  const preuve = preuveDesEcritures(page);
  await simulerJournalErreurs(page);
  const s = surveiller(page);

  type Avance = {
    id: string;
    employee_id: string;
    status: string;
    advance_type?: string;
    requested_amount: number;
    approved_amount?: number | null;
    date_de_versement?: string | null;
    nb_versements?: number | null;
    motif_non_modifiable?: string | null;
    motif_non_annulable?: string | null;
  };

  // Une société avec une avance modifiable d'un salarié aux heures et une
  // annulable d'un salarié au forfait jours ; une avance figée par un bulletin validé.
  const libre = (a: Avance) =>
    a.status !== 'rejected' && !a.motif_non_modifiable && !a.motif_non_annulable && Number(a.nb_versements ?? 0) <= 1;
  const ids = await societesDuCompte(page);
  let reelles: Avance[] = [];
  let parId = new Map<string, Salarie>();
  let aModifier: Avance | undefined;
  let aAnnuler: Avance | undefined;
  let societeFigee: string | undefined;
  for (const id of ids) {
    const avances = (await lireChez<Avance[]>(page, id, '/api/saisies-avances/salary-advances')) ?? [];
    if (!societeFigee && avances.some((a) => (a.motif_non_annulable ?? '').startsWith('Déjà retenue sur le bulletin validé'))) {
      societeFigee = id;
    }
    if (aModifier || !avances.some(libre)) continue;
    const fiches = new Map(((await lireChez<Salarie[]>(page, id, '/api/employees')) ?? []).map((e) => [e.id, e]));
    const h = avances.find((a) => libre(a) && fiches.has(a.employee_id) && !fiches.get(a.employee_id)!.is_forfait_jour);
    const fj = avances.find((a) => libre(a) && fiches.get(a.employee_id)?.is_forfait_jour);
    if (h && fj) {
      [reelles, parId, aModifier, aAnnuler] = [avances, fiches, h, fj];
      await activer(page, id);
    }
  }
  expect(aModifier, 'une avance modifiable d’un salarié aux heures').toBeTruthy();
  expect(aAnnuler, 'une avance annulable d’un salarié au forfait jours, même société').toBeTruthy();
  const nom = (a: Avance) => `${parId.get(a.employee_id)!.first_name} ${parId.get(a.employee_id)!.last_name}`;

  // Les gestes : interceptés, comptés, répondus à la main. La liste relue
  // reprend ce que le serveur aurait enregistré.
  const changees = new Map<string, Record<string, unknown>>();
  const gestes: { chemin: string; corps: unknown }[] = [];
  const AREGENERER =
    "Régénérez le bulletin d'octobre 2026 (brouillon) : il a été calculé avant ce changement, " +
    "et ne se valide plus tant qu'il n'est pas régénéré.";
  await page.route(/\/api\/saisies-avances\/salary-advances(\?.*)?$/, async (route) => {
    if (route.request().method() !== 'GET') return route.fallback();
    const reponse = await route.fetch();
    const liste = (await reponse.json()) as Avance[];
    await route.fulfill({ response: reponse, json: liste.map((a) => ({ ...a, ...(changees.get(a.id) ?? {}) })) });
  });
  await page.route(/\/api\/saisies-avances\/salary-advances\/[^/?]+(\/cancel)?(\?.*)?$/, async (route) => {
    const req = route.request();
    if (req.method() !== 'PATCH') return route.fallback();
    const { pathname } = new URL(req.url());
    const corps = req.postDataJSON() as Record<string, unknown>;
    gestes.push({ chemin: pathname, corps });
    const id = pathname.split('/salary-advances/')[1].split('/')[0];
    const avance = reelles.find((a) => a.id === id)!;
    const apres = pathname.endsWith('/cancel')
      ? {
          status: 'rejected',
          rejection_reason: `Annulée par la RH : ${String(corps.motif ?? '')}`,
          nb_versements: 0,
          motif_non_modifiable: 'Avance annulée : elle ne se modifie plus.',
          motif_non_annulable: 'Avance déjà annulée.',
        }
      : { requested_amount: corps.requested_amount, approved_amount: corps.requested_amount };
    changees.set(id, apres);
    await simuler(route, { ...avance, ...apres, a_regenerer: pathname.endsWith('/cancel') ? null : AREGENERER });
  });

  await page.goto('/salary-advances');
  await expect(page.getByRole('heading', { name: 'Avances & acomptes' })).toBeVisible({ timeout: 60_000 });
  const lignes = page.getByRole('row');
  const montant = (n: number) => `${Number(n).toFixed(2)}€`;
  const ligneModifiee = () => lignes.filter({ hasText: nom(aModifier!) }).filter({ hasText: montant(aModifier!.requested_amount) });
  await expect(ligneModifiee()).toHaveCount(1, { timeout: 60_000 });
  const actives = reelles.filter((a) => a.status !== 'rejected').length;
  const refusees = reelles.length - actives;
  await expect(page.getByRole('button', { name: `Toutes (${actives})` })).toBeVisible();
  await expect(page.getByRole('button', { name: `Annulées ou refusées (${refusees})` })).toBeVisible();

  // --- Modifier : montant tapé au clavier ; trois décimales refusées, puis 300,50.
  await ligneModifiee().getByRole('button', { name: 'Modifier', exact: true }).click();
  const modifier = page.getByRole('dialog', { name: 'Modifier l’avance' });
  await expect(modifier).toBeVisible();
  const champ = modifier.locator('#avance-montant-edit');
  await champ.click();
  await page.keyboard.press('ControlOrMeta+a');
  await page.keyboard.press('Backspace');
  await page.keyboard.type('12,345');
  await expect(modifier.getByText('Deux chiffres après la virgule au plus.')).toBeVisible();
  await expect(modifier.getByRole('button', { name: 'Enregistrer' })).toBeDisabled();
  await page.keyboard.press('ControlOrMeta+a');
  await page.keyboard.press('Backspace');
  await page.keyboard.type('300,5');
  await expect(champ).toHaveValue('300,5');
  await modifier.getByRole('button', { name: 'Enregistrer' }).click();
  await expect.poll(() => gestes.length).toBe(1);
  expect(gestes[0]).toEqual({
    chemin: `/api/saisies-avances/salary-advances/${aModifier!.id}`,
    corps: { requested_amount: 300.5 },
  });
  await expect(modifier).toBeHidden();
  await expect(page.getByText('Avance modifiée').first()).toBeVisible();
  const aRegenerer = page.getByRole('alert').filter({ hasText: 'Bulletins à régénérer' });
  await expect(aRegenerer).toContainText(`${nom(aModifier!)} : ${AREGENERER}`);
  await aRegenerer.getByRole('button', { name: "C'est noté" }).click();
  await expect(aRegenerer).toHaveCount(0);
  await expect(lignes.filter({ hasText: nom(aModifier!) }).filter({ hasText: '300.50€' })).toHaveCount(1);

  // --- Annuler l'avance : motif tapé au clavier.
  const ligneAnnulee = () => lignes.filter({ hasText: nom(aAnnuler!) }).filter({ hasText: montant(aAnnuler!.requested_amount) });
  await ligneAnnulee().getByRole('button', { name: "Annuler l'avance", exact: true }).click();
  const annuler = page.getByRole('dialog', { name: 'Annuler cette avance ?' });
  await expect(annuler).toBeVisible();
  await expect(annuler).toContainText('ne sera plus retenue sur aucun bulletin.');
  if (Number(aAnnuler!.nb_versements ?? 0) === 1) {
    await expect(annuler).toContainText("Son versement enregistré est supprimé : l'export des acomptes ne le montrera plus.");
  }
  await expect(annuler).toContainText('Elle reste visible avec le filtre « Annulées ou refusées ».');
  const motif = 'Saisie en double, déjà remboursée';
  await annuler.locator('#avance-motif-annulation').click();
  await page.keyboard.type(motif);
  await annuler.getByRole('button', { name: 'Annuler l’avance' }).click();
  await expect.poll(() => gestes.length).toBe(2);
  expect(gestes[1]).toEqual({
    chemin: `/api/saisies-avances/salary-advances/${aAnnuler!.id}/cancel`,
    corps: { motif },
  });
  await expect(annuler).toBeHidden();
  await expect(page.getByText('Avance annulée').first()).toBeVisible();

  // --- Filtres : « Toutes » cache l'annulée, « Annulées ou refusées » la montre.
  await expect(page.getByRole('button', { name: `Toutes (${actives - 1})` })).toBeVisible({ timeout: 30_000 });
  await expect(ligneAnnulee()).toHaveCount(0);
  await page.getByRole('button', { name: `Annulées ou refusées (${refusees + 1})` }).click();
  await expect(ligneAnnulee()).toHaveCount(1);
  await expect(ligneAnnulee()).toContainText('Annulée');
  await expect(ligneAnnulee()).toContainText(`Annulée par la RH : ${motif}`);
  await expect(ligneAnnulee().getByRole('button', { name: 'Modifier (impossible : Avance annulée : elle ne se modifie plus.)' })).toBeDisabled();
  await expect(ligneAnnulee().getByRole('button', { name: "Annuler l'avance (impossible : Avance déjà annulée.)" })).toBeDisabled();
  await expect(ligneModifiee()).toHaveCount(0);
  // Mois de versement : celui de l'avance modifiée.
  await page.getByRole('button', { name: `Toutes (${actives - 1})` }).click();
  const moisVersement = String(aModifier!.date_de_versement ?? '').slice(0, 7);
  await page.locator('#filtre-mois-versement').fill(moisVersement);
  await expect(lignes.filter({ hasText: nom(aModifier!) }).filter({ hasText: '300.50€' })).toHaveCount(1);
  await page.getByRole('button', { name: 'Tous les mois' }).click();

  // --- Une avance retenue sur un bulletin validé : boutons grisés, raison du serveur.
  expect(societeFigee, 'une avance retenue sur un bulletin validé').toBeTruthy();
  await activer(page, societeFigee!);
  await page.goto('/salary-advances');
  await expect(page.getByText('Retenue sur un bulletin validé').first()).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole('button', { name: /^Modifier \(impossible : Déjà retenue sur le bulletin validé/ }).first()).toBeDisabled();
  await expect(page.getByRole('button', { name: /^Annuler l'avance \(impossible : Déjà retenue sur le bulletin validé/ }).first()).toBeDisabled();

  await verifierPageSaine(page, s);
  expect(preuve.vues.filter((v) => !v.startsWith('POST /api/client-errors'))).toEqual([
    `PATCH /api/saisies-avances/salary-advances/${aModifier!.id}`,
    `PATCH /api/saisies-avances/salary-advances/${aAnnuler!.id}/cancel`,
  ]);
  expect(preuve.venuesDuServeur, 'écritures répondues par le serveur').toEqual([]);
});

/*
 * Version paie-2026-12-02.4 : l'activité partielle se paie au mois civil (aux
 * heures comme au forfait jours), les brouillons calculés avant portent la
 * marque « à régénérer » ; la fenêtre « Nouveau congé » dit le nom d'usage ; une
 * récupération en attente prend son jour.
 */

const MARQUE_MOIS_CIVIL = /Martine paie maintenant l['’]activité partielle au mois civil/;

test('lot 4 — activité partielle au mois civil (octobre 2026) et brouillons marqués à régénérer', async ({ page }) => {
  test.setTimeout(420_000);
  await page.addInitScript(() => {
    if (window.top === window) localStorage.removeItem('martine-rq-cache-v2');
  });
  const preuve = preuveDesEcritures(page);
  await simulerJournalErreurs(page);
  const s = surveiller(page);

  type LigneAp = {
    employee_id: string;
    nom: string;
    forfait_jours?: boolean;
    calendrier?: { jours: number[]; heures: number } | null;
  };
  type MoisAp = { reglage?: { active?: boolean }; refus: string | null; salaries: LigneAp[] };
  type Bulletin = { id: string; year: number; month: number; status?: string };
  type Detail = { payslip_data?: { recalcul_en_attente?: { motif?: string | null } | null } };

  // Une société en activité partielle dont des jours chômés d'octobre tombent après le 25.
  let recap: MoisAp | undefined;
  for (const id of await societesDuCompte(page)) {
    const mois = await lireChez<MoisAp>(page, id, '/api/activite-partielle/mois?year=2026&month=10');
    if (!mois?.reglage?.active || mois.refus) continue;
    if (mois.salaries.some((x) => (x.calendrier?.jours ?? []).some((j) => j >= 26))) {
      recap = mois;
      await activer(page, id);
      break;
    }
  }
  expect(recap, 'une société en activité partielle, chômée après le 25/10').toBeTruthy();
  const salaries = await lire<Salarie[]>(page, '/api/employees');
  const parId = new Map(salaries.map((e) => [e.id, e]));

  /** Un brouillon du mois qui porte la marque du mois civil. */
  const brouillonMarque = async (e: Salarie, mois: number): Promise<string | null> => {
    const bulletins = (await lire<Bulletin[]>(page, `/api/employees/${e.id}/payslips`)).filter(
      (b) => b.year === 2026 && b.month === mois && b.status === 'brouillon',
    );
    for (const b of bulletins) {
      const detail = await lire<Detail>(page, `/api/payslips/${b.id}`);
      if (MARQUE_MOIS_CIVIL.test(detail.payslip_data?.recalcul_en_attente?.motif ?? '')) return b.id;
    }
    return null;
  };

  // Aux heures : chômé après le 25/10, brouillon d'octobre marqué.
  let heures: { ligne: LigneAp; salarie: Salarie; bulletin: string } | undefined;
  for (const ligne of recap!.salaries) {
    const salarie = parId.get(ligne.employee_id);
    if (!salarie || salarie.is_forfait_jour || !(ligne.calendrier?.jours ?? []).some((j) => j >= 26)) continue;
    const bulletin = await brouillonMarque(salarie, 10);
    if (bulletin) {
      heures = { ligne, salarie, bulletin };
      break;
    }
  }
  expect(heures, 'un salarié aux heures, chômé après le 25/10, brouillon d’octobre marqué').toBeTruthy();
  // Au forfait jours : le brouillon de novembre marqué, sinon celui d'octobre.
  let forfait: { salarie: Salarie; bulletin: string; mois: number } | undefined;
  for (const mois of [11, 10]) {
    for (const salarie of salaries.filter((e) => e.is_forfait_jour)) {
      const bulletin = await brouillonMarque(salarie, mois);
      if (bulletin) {
        forfait = { salarie, bulletin, mois };
        break;
      }
    }
    if (forfait) break;
  }
  expect(forfait, 'un salarié au forfait jours avec un brouillon marqué').toBeTruthy();
  console.log(`[lot 4] forfait jours : brouillon marqué de ${forfait!.mois}/2026`);

  // La validation ne part pas : comptée si elle partait, répondue à la main.
  const validations: string[] = [];
  await page.route(/\/api\/payslips\/[^/]+\/validate(\?.*)?$/, async (route) => {
    if (route.request().method() !== 'POST') return route.fallback();
    validations.push(route.request().url());
    await simuler(route, { detail: 'simulée' }, 409);
  });
  // L'aperçu ne fait que rendre le bulletin (POST sans écriture) : répondu à la main.
  await page.route(/\/api\/payslips\/[^/]+\/preview(\?.*)?$/, async (route) => {
    if (route.request().method() !== 'POST') return route.fallback();
    await simuler(route, { html: '<p>Aperçu QA</p>' });
  });

  // --- Onglet « Activité partielle » d'octobre : le mois entier, 26 au 31/10 compris.
  await page.goto('/suivi-temps-travail?tab=activite-partielle');
  await expect(page.getByTestId('ap-consigne')).toContainText(
    'Ce tableau récapitule le mois entier, du 1er au dernier jour, comme le bulletin.',
    { timeout: 60_000 },
  );
  const selecteur = (libelle: string) =>
    page
      .locator('div')
      .filter({ has: page.locator('p', { hasText: new RegExp(`^${libelle}$`) }) })
      .last()
      .getByRole('combobox');
  await selecteur('Année').click();
  await page.getByRole('option', { name: '2026', exact: true }).click();
  await selecteur('Mois').click();
  await page.getByRole('option', { name: 'Octobre', exact: true }).click();
  await expect(page.getByText('Heures chômées de Octobre 2026')).toBeVisible();
  const lignesAp = [heures!.ligne, ...recap!.salaries.filter((l) => l.employee_id === forfait!.salarie.id)];
  for (const ligne of lignesAp) {
    const cal = ligne.calendrier;
    if (!cal) continue;
    const apres25 = cal.jours.filter((j) => j >= 26);
    const cellule = page.getByRole('row').filter({ hasText: ligne.nom }).getByTestId('ap-calendrier');
    await expect(cellule).toContainText(`${cal.jours.length} j · ${cal.heures.toLocaleString('fr-FR')} h`, {
      timeout: 30_000,
    });
    console.log(
      `[lot 4] récap ${ligne.forfait_jours ? 'forfait' : 'heures'} : ${cal.jours.length} j dont ${apres25.length} après le 25 ` +
        `(${apres25.join(', ')}) ; écran : « ${(await cellule.innerText()).replace(/\s+/g, ' ')} »`,
    );
  }
  expect(heures!.ligne.calendrier!.jours.some((j) => j >= 26)).toBe(true);

  // --- La ligne de période au-dessus du calendrier de la fiche, aux heures et au forfait.
  for (const salarie of [heures!.salarie, forfait!.salarie]) {
    await page.goto(`/employees/${salarie.id}?tab=calendrier&year=2026&month=10`);
    await expect(page.getByTestId('periode-du-bulletin')).toContainText(
      /Activité partielle : le mois civil, jusqu['’]à la sortie\./,
      { timeout: 60_000 },
    );
  }

  // --- Brouillons marqués : la phrase, et la validation bloquée avec sa raison.
  for (const id of [heures!.bulletin, forfait!.bulletin]) {
    await page.goto(`/payslips/${id}/edit`);
    const bandeau = page.getByTestId('recalcul-en-attente');
    await expect(bandeau).toBeVisible({ timeout: 60_000 });
    await expect(bandeau).toContainText(MARQUE_MOIS_CIVIL);
    await expect(bandeau).toContainText('Régénérez-le avant de le valider.');
    const valider = page.getByRole('button', { name: 'Valider le bulletin' });
    await expect(valider).toBeDisabled();
    const raison = await valider.getAttribute('title');
    expect(raison, 'la raison du blocage au survol').toBeTruthy();
    console.log(`[lot 4] « Valider le bulletin » grisé : « ${raison} »`);
  }
  expect(validations, 'aucune validation envoyée').toEqual([]);

  await verifierPageSaine(page, s);
  expect(
    preuve.vues.filter((v) => !v.startsWith('POST /api/client-errors') && !/^POST \/api\/payslips\/[^/]+\/preview$/.test(v)),
  ).toEqual([]);
  expect(preuve.venuesDuServeur, 'écritures répondues par le serveur').toEqual([]);
});

test('lot 5 — « Nouveau congé » au nom d’usage ; une récupération en attente prend son jour', async ({ page }) => {
  test.setTimeout(360_000);
  await page.addInitScript(() => {
    if (window.top === window) localStorage.removeItem('martine-rq-cache-v2');
  });
  const preuve = preuveDesEcritures(page);
  await simulerJournalErreurs(page);
  const s = surveiller(page);

  // Une société au compteur de récupération, des salariés aux heures qui ont un nom d'usage.
  const candidats: Salarie[] = [];
  for (const id of await societesDuCompte(page)) {
    const reglage = await lireChez<{ hour_account_enabled?: boolean }>(page, id, '/api/modulation/settings');
    if (!reglage?.hour_account_enabled) continue;
    const salaries = (await lireChez<Salarie[]>(page, id, '/api/employees')) ?? [];
    for (const e of salaries.filter(
      (x) => !x.is_forfait_jour && x.employment_status === 'actif' && x.nom_usage?.trim() && x.nom_usage.trim() !== x.last_name,
    )) {
      const soldes = await lireChez<{ balances: { type: string }[] }>(page, id, `/api/absences/employees/${e.id}/balances`);
      if (soldes?.balances.some((b) => b.type === 'Récupération / modulation')) candidats.push(e);
    }
    if (candidats.length > 0) {
      await activer(page, id);
      break;
    }
  }
  expect(candidats.length, 'un salarié aux heures avec un nom d’usage et un compteur de récupération').toBeGreaterThan(0);

  // Une récupération EN ATTENTE simulée sur un jour : ajoutée à la liste des absences relue.
  const enAttente = new Map<string, string[]>();
  await page.route(/\/api\/absences\/employees\/[^/?]+(\?.*)?$/, async (route) => {
    if (route.request().method() !== 'GET') return route.fallback();
    const id = new URL(route.request().url()).pathname.split('/').pop() ?? '';
    const reponse = await route.fetch();
    const reelles = await reponse.json().catch(() => null);
    if (!Array.isArray(reelles) || !enAttente.has(id)) return route.fulfill({ response: reponse });
    const simulee = {
      id: 'qa-attente',
      employee_id: id,
      type: 'recuperation_modulation',
      status: 'pending',
      selected_days: enAttente.get(id),
      heures_par_jour: null,
    };
    await route.fulfill({ response: reponse, json: [...reelles, simulee] });
  });

  await page.goto('/schedules');
  await expect(page.getByTestId('grille-planning')).toBeVisible({ timeout: 90_000 });
  await expect(page).toHaveURL(/[?&]month=\d{4}-\d{2}/);
  const [annee, mois] = (new URL(page.url()).searchParams.get('month') ?? '').split('-').map(Number);
  const trouve = await salarieADeuxJoursTravailles(page, candidats, annee, mois);
  expect(trouve, 'un salarié au nom d’usage avec deux jours travaillés dans la semaine affichée').toBeTruthy();
  const salarie = trouve!.salarie;
  const [libre, attente] = trouve!.jours;
  enAttente.set(salarie.id, [`${annee}-${deux(mois)}-${deux(attente)}`]);
  const caseDu = (jour: number) =>
    page.getByRole('button', { name: `Éditer le ${jour} pour ${nomAffiche(salarie)}`, exact: true });

  // --- Le jour de la demande en attente : grisé, avec la raison.
  await caseDu(attente).click();
  await expect(page.getByTestId('choisir-recuperation-jour')).toBeDisabled({ timeout: 20_000 });
  await expect(page.getByTestId('recuperation-indisponible')).toHaveText('Récupération déjà posée ce jour.');
  await page.keyboard.press('Escape');

  // --- Un autre jour : la fenêtre « Nouveau congé » nomme le salarié par son nom d'usage.
  await caseDu(libre).click();
  await expect(page.getByTestId('choisir-recuperation-jour')).toBeEnabled({ timeout: 20_000 });
  await page.getByTestId('choisir-recuperation-jour').click();
  const fenetre = page.getByRole('dialog', { name: 'Nouveau congé' });
  const employe = fenetre.locator('#absence-employee');
  await expect(employe).toBeVisible({ timeout: 30_000 });
  await expect(employe).toHaveText(nomAffiche(salarie));
  await expect(employe).not.toContainText(salarie.last_name);
  await fenetre.getByRole('button', { name: 'Annuler', exact: true }).click();
  await expect(fenetre).toBeHidden();

  // --- Même garde dans le tiroir : le jour en attente sélectionné grise le bouton.
  await page.getByRole('button', { name: 'Ouvrir le calendrier complet' }).first().click();
  const tiroir = page.getByRole('dialog', { name: new RegExp(`^Calendrier — ${echapper(nomAffiche(salarie))}`) });
  const bouton = tiroir.getByTestId('poser-recuperation');
  await expect(bouton).toBeVisible({ timeout: 30_000 });
  await tiroir.getByRole('checkbox', { name: `Sélectionner le jour ${attente}`, exact: true }).click();
  await expect(bouton).toBeDisabled();
  await expect(tiroir.getByTestId('poser-recuperation-enveloppe')).toHaveAttribute('title', 'Récupération déjà posée ce jour.');
  await page.keyboard.press('Escape');

  await verifierPageSaine(page, s);
  expect(preuve.vues.filter((v) => !v.startsWith('POST /api/client-errors'))).toEqual([]);
  expect(preuve.venuesDuServeur, 'écritures répondues par le serveur').toEqual([]);
});
