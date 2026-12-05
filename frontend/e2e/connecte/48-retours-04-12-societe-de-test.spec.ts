import type { Page, Request } from '@playwright/test';
import { surveiller, verifierPageSaine } from '../helpers/erreurs';
import { ecrireDans, expect, lireDans, test, type SocieteDeTest } from '../helpers/societeDeTest';

/*
 * Retours de la séance du 04/12/2026 (paie-2026-12-05.1), joués pour de vrai
 * dans une société de test créée, puis réinitialisée et supprimée par la
 * fixture `societeDeTest` (helpers/societeDeTest.ts), même si le test échoue :
 * 1. Tableau de bord : une seule sorte de tâche, le titre la nomme
 *    (« 1 calendrier de novembre à compléter »), pas « 1 action en attente ».
 * 2. Fiche ouverte depuis la liste : le calendrier montre le mois de paie
 *    (jusqu'au 15, le mois précédent), « Paie de novembre 2026 », l'adresse
 *    porte month=AAAA-MM ; un autre mois le dit, avec un bouton pour revenir.
 * 3. Semaine type : vide, elle le dit et ne s'applique pas ; « 7,5 » tapé à la
 *    française est gardé, appliqué et enregistré (le mois précédent).
 * 4. « Copier un mois… » : source au choix, aperçu de la semaine copiée, mois
 *    sans planning refusé, copie puis « Annuler » : rien n'est enregistré.
 * 5. IBAN faux : « IBAN à vérifier », « Corriger l'IBAN », rien n'est enregistré.
 * 6. Prévoyance : une formule non-cadre dans la société ; à la création d'un
 *    salarié, elle est attribuée d'office et le formulaire le dit.
 * 7. Congés : « du … au … » et « Plusieurs salariés » ; un congé sans solde
 *    posé à deux, puis annulé : les jours reviennent avec leurs heures prévues.
 *
 * Les écritures jouées sont déclarées dans e2e/ecritures.json : la garde
 * vérifie qu'elles le sont toutes, et bloque les autres.
 */

type Jour = { jour: number; type: string; heures_prevues?: number | null };
type Calendrier = { calendrier_prevu?: Jour[] | null };
type Mois = { year: number; month: number };
type Salarie = {
  id: string;
  first_name: string;
  last_name: string;
  coordonnees_bancaires?: { iban?: string | null } | null;
  specificites_paie?: { prevoyance?: { formule_id?: string | null; adhesion?: boolean; attribuee_d_office?: boolean } } | null;
};

const IBAN_FAUX = 'FR7630006000011234567890188';
const deux = (n: number) => String(n).padStart(2, '0');
const cle = (m: Mois) => `${m.year}-${deux(m.month)}`;
const decaler = (m: Mois, n: number): Mois => {
  const d = new Date(m.year, m.month - 1 + n, 1);
  return { year: d.getFullYear(), month: d.getMonth() + 1 };
};
const nomDuMois = (m: Mois) => new Date(m.year, m.month - 1, 1).toLocaleString('fr-FR', { month: 'long' });
const echapper = (t: string) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/** Le deuxième lundi du mois (jour du mois), et le mardi qui suit. */
function deuxiemeLundi(m: Mois): number {
  for (let j = 8; j <= 14; j += 1) if (new Date(m.year, m.month - 1, j).getDay() === 1) return j;
  throw new Error('pas de lundi');
}

async function prevu(page: Page, societe: SocieteDeTest, salarieId: string, m: Mois): Promise<Jour[]> {
  const c = await lireDans<Calendrier>(page, societe, `/api/employees/${salarieId}/planned-calendar?year=${m.year}&month=${m.month}`);
  return c.calendrier_prevu ?? [];
}

const jourDe = (jours: Jour[], n: number) => jours.find((j) => j.jour === n);

/**
 * Le mois affiché est chargé : la grille et le bandeau des heures sont là. Avant
 * (≈ 1 s après un changement de mois), « Appliquer » et « Copier un mois… » sont
 * cliquables mais sans effet, sans message (relevé le 05/12).
 */
async function moisCharge(page: Page) {
  await expect(page.getByTestId('grille-du-mois')).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText(/^H\. prévues$/i)).toBeVisible({ timeout: 60_000 });
}

/** Le libellé du mois affiché dans l'en-tête du calendrier de la fiche. */
function enTeteDuMois(page: Page, m: Mois) {
  return page.getByText(new RegExp(`^${nomDuMois(m)} ${m.year}$`, 'i'));
}

test('société de test : tableau de bord, mois de paie de la fiche, semaine type, copie d’un mois, IBAN, prévoyance d’office, congé à plusieurs annulé', async ({
  page,
  societeDeTest: societe,
}) => {
  test.setTimeout(600_000);
  // Quitter un calendrier modifié demande confirmation (beforeunload) : on quitte.
  page.on('dialog', (d) => void d.accept());

  // Le mois de paie, par la règle de l'écran et l'heure du navigateur (Paris).
  const paie: Mois = await page.evaluate(() => {
    const maintenant = new Date();
    const d = new Date(maintenant.getFullYear(), maintenant.getMonth(), 1);
    if (maintenant.getDate() <= 15) d.setMonth(d.getMonth() - 1);
    return { year: d.getFullYear(), month: d.getMonth() + 1 };
  });
  const precedent = decaler(paie, -1);
  const suivant = decaler(paie, 1);
  const embauche = decaler(paie, -2);
  console.log(`[société de test] paie en cours : ${cle(paie)}`);

  // Une formule de prévoyance pour les non-cadres (la société de test n'en a pas).
  const formule = await ecrireDans<{ id: string; libelle: string }>(page, societe, 'POST', '/api/prevoyance-formules', {
    json: {
      libelle: 'Prévoyance QA non-cadres',
      statut_categoriel: 'non_cadre',
      lignes: [{ libelle: 'Prévoyance QA', salarial: 0.005, patronal: 0.01, base: 'brut' }],
    },
  });

  // Un salarié aux heures, fiche complète, embauché deux mois avant la paie en cours.
  const a = await ecrireDans<{ id: string }>(page, societe, 'POST', '/api/employees', {
    multipart: {
      data: JSON.stringify({
        first_name: 'Camille',
        last_name: 'SEMAINE',
        nir: '290017505612320',
        date_naissance: '1990-01-15',
        adresse: { rue: '1 rue de l’Essai', code_postal: '75001', ville: 'Paris' },
        job_title: 'Opératrice QA',
        hire_date: `${cle(embauche)}-01`,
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

  const s = surveiller(page);
  const enregistrementsDuCalendrier: Request[] = [];
  page.on('request', (r) => {
    if (r.method() === 'POST' && /\/calendar-save$/.test(new URL(r.url()).pathname)) enregistrementsDuCalendrier.push(r);
  });

  // 1. Tableau de bord : une seule sorte de tâche, le titre la nomme.
  await page.goto('/');
  const titre = page.getByTestId('actions-en-attente');
  await expect(titre).toBeVisible({ timeout: 90_000 });
  await page.waitForLoadState('networkidle', { timeout: 30_000 }).catch(() => undefined);
  const duMois = /^[aeiouéèêh]/i.test(nomDuMois(paie)) ? `d’${nomDuMois(paie)}` : `de ${nomDuMois(paie)}`;
  const detailDesActions = page.getByTestId('detail-des-actions');
  console.log(
    `[tableau de bord] « ${await titre.innerText()} »` +
      ((await detailDesActions.count()) ? ` ; « ${await detailDesActions.innerText()} »` : ''),
  );
  await expect(titre).toHaveText(new RegExp(`^calendriers? ${echapper(duMois).replace('’', "['’]")} à compléter$`));
  await expect(detailDesActions).toHaveCount(0);

  // 2. La fiche, ouverte depuis la liste : le calendrier montre le mois de paie.
  await page.goto('/employees');
  const ligne = page.getByRole('row').filter({ hasText: 'SEMAINE' });
  await expect(ligne).toBeVisible({ timeout: 60_000 });
  await ligne.getByRole('cell').first().click();
  await page.waitForURL(new RegExp(`/employees/${a.id}`), { timeout: 30_000 });
  await page.getByRole('tab', { name: 'Calendrier' }).click();
  await expect(page).toHaveURL(/tab=calendrier/);
  await expect(page).toHaveURL(new RegExp(`month=${cle(paie)}(&|$)`));
  const moisDePaie = page.getByTestId('mois-de-paie-fiche');
  await expect(moisDePaie).toContainText(`Paie de ${nomDuMois(paie)} ${paie.year}`, { timeout: 60_000 });
  await expect(enTeteDuMois(page, paie)).toBeVisible();
  const autreMois = page.getByTestId('autre-mois-que-la-paie');
  await expect(autreMois).toHaveCount(0);

  // Le mois suivant : le bandeau le dit, et ramène à la paie en cours.
  await enTeteDuMois(page, paie).locator('xpath=following-sibling::button[1]').click();
  await expect(enTeteDuMois(page, suivant)).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`month=${cle(suivant)}(&|$)`));
  const avecAnnee = suivant.year !== paie.year;
  const nom = (m: Mois) => (avecAnnee ? `${nomDuMois(m)} ${m.year}` : nomDuMois(m));
  await expect(autreMois).toContainText(`Vous êtes sur ${nom(suivant)}, la paie en cours est ${nom(paie)}.`);
  await expect(moisDePaie).toContainText(`Paie de ${nomDuMois(paie)} ${paie.year}`);
  await autreMois.getByRole('button', { name: `Revenir à ${nom(paie)}` }).click();
  await expect(enTeteDuMois(page, paie)).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`month=${cle(paie)}(&|$)`));
  await expect(autreMois).toHaveCount(0);

  // 3. Semaine type, sur le mois précédent : vide, elle le dit et ne s'applique pas.
  await enTeteDuMois(page, paie).locator('xpath=preceding-sibling::button[1]').click();
  await expect(enTeteDuMois(page, precedent)).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`month=${cle(precedent)}(&|$)`));
  await expect(autreMois).toContainText(`Vous êtes sur ${nomDuMois(precedent)}`);
  await moisCharge(page);
  const jours = ['lundi', 'mardi', 'mercredi', 'jeudi', 'vendredi', 'samedi', 'dimanche'];
  const caseDu = (jour: string) => page.getByLabel(`Heures du ${jour}`, { exact: true });
  await expect(caseDu('lundi')).toBeVisible({ timeout: 60_000 });
  for (const jour of jours) await caseDu(jour).fill('');
  const appliquer = page.getByRole('button', { name: 'Appliquer au mois' });
  const appliquerEtEnregistrer = page.getByRole('button', { name: 'Appliquer et enregistrer' });
  await expect(page.getByTestId('modele-vide')).toContainText('Le modèle est vide');
  await expect(appliquer).toBeDisabled();
  await expect(appliquerEtEnregistrer).toBeDisabled();

  // « 7,5 » tapé à la française est gardé (le champ nombre le rendait vide).
  await caseDu('lundi').pressSequentially('7,5');
  await expect(caseDu('lundi')).toHaveValue('7,5');
  for (const jour of ['mardi', 'mercredi', 'jeudi', 'vendredi']) await caseDu(jour).pressSequentially('7');
  await expect(page.getByTestId('modele-vide')).toHaveCount(0);
  await expect(appliquer).toBeEnabled();
  await appliquerEtEnregistrer.click();
  const confirmation = page.getByRole('alertdialog', { name: 'Appliquer le modèle et enregistrer ?' });
  await expect(confirmation).toBeVisible();
  const enregistre = page.waitForResponse(
    (r) => r.request().method() === 'POST' && /\/calendar-save$/.test(new URL(r.url()).pathname),
    { timeout: 90_000 },
  );
  await confirmation.getByRole('button', { name: 'Confirmer' }).click();
  expect((await enregistre).status(), 'enregistrement du mois précédent').toBeLessThan(400);
  const lundi = deuxiemeLundi(precedent);
  await expect
    .poll(async () => {
      const j = await prevu(page, societe, a.id, precedent);
      return [jourDe(j, lundi)?.type, jourDe(j, lundi)?.heures_prevues, jourDe(j, lundi + 1)?.heures_prevues];
    }, { timeout: 30_000 })
    .toEqual(['travail', 7.5, 7]);

  // 4. « Copier un mois… » vers la paie en cours : aperçu, puis « Annuler ».
  const avantLaCopie = await prevu(page, societe, a.id, paie);
  await enTeteDuMois(page, precedent).locator('xpath=following-sibling::button[1]').click();
  await expect(enTeteDuMois(page, paie)).toBeVisible();
  await moisCharge(page);
  await page.getByRole('button', { name: 'Copier un mois…' }).click();
  const copie = page.getByRole('dialog', { name: 'Copier un mois' });
  await expect(copie).toBeVisible();
  await expect(copie.getByTestId('copier-depuis')).toContainText(new RegExp(`${nomDuMois(precedent)} ${precedent.year}`, 'i'));
  await expect(copie.getByTestId('semaine-copiee')).toContainText(/Lundi\s*:\s*7,5 h/, { timeout: 30_000 });
  await expect(copie.getByTestId('semaine-copiee')).toContainText(/Mardi\s*:\s*7 h/);
  await expect(copie.getByTestId('ce-qui-est-copie')).toContainText(new RegExp(`de ${nomDuMois(paie)} ${paie.year} (change|changent)`));

  // Un mois sans planning (l'embauche, jamais enregistrée) : rien à copier.
  await copie.getByTestId('copier-depuis').click();
  await page.getByRole('option', { name: new RegExp(`^${nomDuMois(embauche)} ${embauche.year}$`, 'i') }).click();
  await expect(copie.getByTestId('ce-qui-est-copie')).toContainText('n’a aucun planning enregistré', { timeout: 30_000 });
  await expect(copie.getByTestId('confirmer-copie-mois')).toBeDisabled();
  await copie.getByTestId('copier-depuis').click();
  await page.getByRole('option', { name: new RegExp(`^${nomDuMois(precedent)} ${precedent.year}$`, 'i') }).click();
  await expect(copie.getByTestId('semaine-copiee')).toContainText(/Lundi\s*:\s*7,5 h/, { timeout: 30_000 });
  await copie.getByTestId('confirmer-copie-mois').click();
  await expect(copie).toBeHidden();
  // Le message lui-même (la zone des notifications), pas sa copie lue à l'écran.
  const messages = page.locator('[data-zone-notifications] li');
  const toastCopie = messages.filter({ hasText: new RegExp(`${nomDuMois(precedent)} ${precedent.year} copié`, 'i') });
  await expect(toastCopie).toBeVisible();
  await expect(toastCopie).toContainText('Pensez à enregistrer');
  await toastCopie.getByRole('button', { name: 'Annuler', exact: true }).click();
  await expect(messages.filter({ hasText: 'Copie annulée' })).toBeVisible();
  expect(await prevu(page, societe, a.id, paie), 'rien d’enregistré par la copie annulée').toEqual(avantLaCopie);
  expect(enregistrementsDuCalendrier, 'un seul enregistrement du calendrier (la semaine type)').toHaveLength(1);

  // 5. IBAN faux sur la fiche : confirmation « IBAN à vérifier », puis « Corriger l’IBAN ».
  await page.goto(`/employees/${a.id}?modifier=fiche`);
  const fiche = page.getByRole('dialog').filter({ has: page.getByLabel('IBAN', { exact: true }) });
  await expect(fiche).toBeVisible({ timeout: 60_000 });
  await fiche.getByLabel('IBAN', { exact: true }).fill(IBAN_FAUX);
  await fiche.getByRole('button', { name: /^enregistrer/i }).click();
  const confirmationIban = page.getByTestId('confirmation-iban');
  await expect(confirmationIban).toBeVisible();
  await expect(confirmationIban.getByRole('heading', { name: 'IBAN à vérifier' })).toBeVisible();
  await confirmationIban.getByRole('button', { name: 'Corriger l’IBAN' }).click();
  await expect(confirmationIban).toBeHidden();
  await expect(fiche.getByLabel('IBAN', { exact: true })).toBeFocused();
  await expect(fiche.getByLabel('IBAN', { exact: true })).toHaveValue(IBAN_FAUX);
  await fiche.getByRole('button', { name: 'Fermer', exact: true }).click();
  await expect(fiche).toBeHidden();
  const ficheA = await lireDans<Salarie>(page, societe, `/api/employees/${a.id}`);
  expect(ficheA.coordonnees_bancaires?.iban ?? '', 'IBAN non enregistré').not.toContain('7630006000011234567890188');

  // 6. Prévoyance d'office à la création d'un salarié non-cadre.
  await page.goto('/payroll');
  await expect(page.getByText(/gestion de la paie/i).first()).toBeVisible({ timeout: 60_000 });
  await page.getByRole('button', { name: /nouveau collaborateur/i }).click();
  const creation = page.getByRole('dialog', { name: /nouveau collaborateur/i });
  await expect(creation).toBeVisible();
  await creation.getByLabel(/^prénom/i).fill('Dominique');
  await creation.getByLabel(/^nom/i).fill('PREVOYANCE');
  await creation.getByRole('tab', { name: 'Contrat' }).click();
  await creation.getByLabel(/date d'entrée/i).fill(`${cle(embauche)}-01`);
  await creation.getByLabel(/intitulé du poste/i).fill('Opérateur QA');
  await creation.getByRole('tab', { name: 'Rémunération' }).click();
  await creation.getByLabel(/salaire de base mensuel/i).fill('2100');
  await creation.getByRole('tab', { name: 'Spécificités' }).click();
  const dOffice = creation.getByTestId('prevoyance-d-office');
  await expect(dOffice).toBeVisible({ timeout: 30_000 });
  await expect(dOffice).toContainText('attribuée d\'office selon le statut');
  await expect(dOffice).toContainText(`« ${formule.libelle} »`);
  await expect(creation.getByRole('checkbox', { name: /Adhésion prévoyance \(non-cadre\)/ })).toBeChecked();
  const cree = page.waitForResponse(
    (r) => r.request().method() === 'POST' && new URL(r.url()).pathname === '/api/employees',
    { timeout: 90_000 },
  );
  await creation.getByRole('button', { name: /enregistrer le salarié|informations? à compléter/i }).click();
  expect((await cree).status(), 'création du salarié').toBeLessThan(400);
  const recap = page.getByTestId('recap-nouveau-salarie');
  await expect(recap.getByText('Fiche créée : Dominique PREVOYANCE')).toBeVisible({ timeout: 60_000 });
  await recap.getByRole('button', { name: 'Fermer' }).click();
  const b = (await lireDans<Salarie[]>(page, societe, '/api/employees')).find((e) => e.last_name === 'PREVOYANCE');
  expect(b, 'salarié créé à l’écran').toBeTruthy();
  const ficheB = await lireDans<Salarie>(page, societe, `/api/employees/${b!.id}`);
  expect(ficheB.specificites_paie?.prevoyance, 'prévoyance attribuée d’office').toMatchObject({
    adhesion: true,
    formule_id: formule.id,
  });

  // 7. Un congé sans solde à deux, « du … au … », puis annulé : les jours reviennent.
  const mardi = lundi + 1;
  const du = `${cle(precedent)}-${deux(lundi)}`;
  const au = `${cle(precedent)}-${deux(mardi)}`;
  await page.goto('/leaves');
  await page.getByRole('button', { name: 'Nouveau congé' }).click({ timeout: 60_000 });
  const conge = page.getByRole('dialog', { name: 'Nouveau congé' });
  await expect(conge).toBeVisible();
  await conge.getByTestId('pose-plusieurs-salaries').click();
  const choix = conge.getByTestId('choix-des-salaries');
  await expect(choix).toBeVisible();
  await choix.getByText('Camille SEMAINE').click();
  await choix.getByText('Dominique PREVOYANCE').click();
  await conge.locator('#absence-type').click();
  await page.getByRole('option', { name: 'Congé sans solde' }).click();
  await expect(conge.getByTestId('periode-du-au')).toBeVisible();
  await conge.locator('#periode-du').fill(du);
  await conge.locator('#periode-au').fill(au);
  await conge.getByRole('button', { name: 'Ajouter ces jours' }).click();
  await expect(conge.getByTestId('note-periode')).toHaveText('2 jours ajoutés (du lundi au vendredi).');
  const pose = page.waitForResponse(
    (r) => r.request().method() === 'POST' && new URL(r.url()).pathname === '/api/absences/requests/bulk',
    { timeout: 90_000 },
  );
  await conge.getByRole('button', { name: 'Poser pour 2 salariés' }).click();
  expect((await pose).status(), 'pose groupée').toBeLessThan(400);
  const bilan = conge.getByTestId('bilan-pose-groupee');
  await expect(bilan).toBeVisible({ timeout: 60_000 });
  console.log(`[congés] bilan : ${(await bilan.innerText()).replace(/\s+/g, ' ')}`);
  await expect(bilan).toContainText('Camille SEMAINE');
  // Le bilan ne conseille que des gestes des écrans de la RH (« Ne remplir que
  // les jours vides » n'existe qu'à l'import de la plateforme).
  await expect(bilan).not.toContainText('jours vides');
  await conge.getByTestId('fermer-bilan-pose-groupee').click();
  await expect(conge).toBeHidden();

  await expect
    .poll(async () => {
      const j = await prevu(page, societe, a.id, precedent);
      return [jourDe(j, lundi)?.type, jourDe(j, mardi)?.type];
    }, { timeout: 30_000 })
    .not.toContain('travail');

  // Annulé depuis l'historique : les jours reviennent avec leurs heures prévues.
  await page.getByRole('tab', { name: 'Historique' }).click();
  const validees = page.getByRole('row').filter({ hasText: 'Validée' });
  await expect(validees.first()).toBeVisible({ timeout: 60_000 });
  const nombre = await validees.count();
  for (let i = 0; i < nombre; i += 1) {
    await validees.first().getByRole('button', { name: 'Annuler', exact: true }).click();
    const annuler = page.getByRole('alertdialog', { name: 'Annuler cette absence ?' });
    const statut = page.waitForResponse(
      (r) => r.request().method() === 'PATCH' && /\/api\/absences\/requests\/[^/]+\/status$/.test(new URL(r.url()).pathname),
      { timeout: 60_000 },
    );
    await annuler.getByRole('button', { name: 'Annuler l\'absence' }).click();
    expect((await statut).status(), 'annulation du congé').toBeLessThan(400);
    await expect(validees).toHaveCount(nombre - i - 1, { timeout: 30_000 });
  }
  await expect
    .poll(async () => {
      const j = await prevu(page, societe, a.id, precedent);
      return [jourDe(j, lundi)?.type, jourDe(j, lundi)?.heures_prevues, jourDe(j, mardi)?.type, jourDe(j, mardi)?.heures_prevues];
    }, { timeout: 30_000 })
    .toEqual(['travail', 7.5, 'travail', 7]);

  await verifierPageSaine(page, s);
});
