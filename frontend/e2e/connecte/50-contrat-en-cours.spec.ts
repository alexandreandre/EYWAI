import { surveiller, verifierPageSaine } from '../helpers/erreurs';
import { ecrireDans, expect, lireDans, test } from '../helpers/societeDeTest';

/*
 * Retour du 09/12/2026 : sur la carte « Contrats », prolonger le CDD, le passer en
 * CDI, au même endroit. Joué pour de vrai dans une société de test créée, puis
 * réinitialisée et supprimée par la fixture `societeDeTest`, même si le test échoue.
 *
 * 1. Un CDD qui finit dans 14 jours : la carte pose la question, trois gestes.
 * 2. « Prolonger le CDD » : le récapitulatif (renouvellement 1 sur 2), puis
 *    l'enregistrement ; la fiche porte la nouvelle fin et le renouvellement.
 * 3. « Passer en CDI » le lendemain de la nouvelle fin : la fiche est en CDI sans
 *    fin, l'historique garde le CDD, la note DSN garde l'ancienne nature (02).
 *
 * Les écritures jouées sont déclarées dans e2e/ecritures.json.
 */

type Fiche = {
  contract_type: string;
  contract_end_date: string | null;
  specificites_paie?: { historique_contrat?: { evenement: string; rang?: number; nouvelle_fin?: string }[] };
  classification_conventionnelle?: { nature_changement?: { date: string; anciens: Record<string, string> } };
};

function iso(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

function plus(d: Date, jours: number): Date {
  const r = new Date(d);
  r.setDate(r.getDate() + jours);
  return r;
}

/** La carte entière (titre et contrats passés compris), pour l'image du message. */
async function photoDeLaCarte(page: import('@playwright/test').Page, chemin: string) {
  const boite = await page.getByTestId('contrat-en-cours').boundingBox();
  if (!boite) return;
  await page.screenshot({
    path: chemin,
    clip: { x: boite.x - 26, y: boite.y - 110, width: boite.width + 52, height: boite.height + 185 },
  });
}

function jjmmaaaa(isoDate: string): string {
  const [a, m, j] = isoDate.split('-');
  return `${j}/${m}/${a}`;
}

test('société de test : prolonger un CDD puis le passer en CDI depuis la carte « Contrats »', async ({
  page,
  societeDeTest: societe,
}, testInfo) => {
  test.setTimeout(300_000);
  const aujourdHui = new Date(await page.evaluate(() => new Date().toISOString()));
  aujourdHui.setHours(12, 0, 0, 0);
  const embauche = iso(plus(aujourdHui, -60));
  const fin = iso(plus(aujourdHui, 14));
  const nouvelleFin = iso(plus(aujourdHui, 104));
  const debutCdi = iso(plus(aujourdHui, 105));

  const salarie = await ecrireDans<{ id: string }>(page, societe, 'POST', '/api/employees', {
    multipart: {
      data: JSON.stringify({
        first_name: 'Claude',
        last_name: 'RENOUVELLE',
        nir: '190017505612386',
        date_naissance: '1990-01-15',
        adresse: { rue: '1 rue de l’Essai', code_postal: '75001', ville: 'Paris' },
        job_title: 'Opérateur QA',
        hire_date: embauche,
        contract_type: 'CDD',
        contract_end_date: fin,
        statut: 'Non-Cadre',
        is_temps_partiel: false,
        duree_hebdomadaire: 35,
        salaire_de_base: { valeur: 2000 },
        classification_conventionnelle: { motif_recours: '02' },
        specificites_paie: {},
        email: null,
      }),
      generate_pdf_contract: 'false',
    },
  });

  const s = surveiller(page);

  // 1. La carte pose la question, trois gestes.
  await page.goto(`/employees/${salarie.id}`);
  const carte = page.getByTestId('contrat-en-cours');
  await expect(carte).toBeVisible({ timeout: 90_000 });
  await expect(carte.getByTestId('pastille-fin')).toHaveText('Fin dans 14 jours');
  await expect(carte).toContainText(`Que se passe-t-il le ${jjmmaaaa(fin)} ?`);
  await expect(carte.getByRole('button', { name: 'Prolonger le CDD' })).toBeVisible();
  await expect(carte.getByRole('button', { name: 'Passer en CDI' })).toBeVisible();
  await expect(carte.getByRole('button', { name: 'Préparer la sortie' })).toBeVisible();
  await carte.scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('1-avant-le-terme.png') });
  await photoDeLaCarte(page, testInfo.outputPath('carte-1-avant-le-terme.png'));

  // 2. Prolonger.
  await carte.getByRole('button', { name: 'Prolonger le CDD' }).click();
  const prolonger = page.getByRole('dialog', { name: 'Prolonger le CDD' });
  await expect(prolonger).toBeVisible();
  await prolonger.getByLabel('Nouvelle date de fin').fill(nouvelleFin);
  await expect(prolonger.getByLabel('Avenant signé le')).toHaveValue(iso(aujourdHui));
  const recap = prolonger.getByTestId('recap-prolongation');
  await expect(recap).toContainText('Renouvellement 1 sur 2');
  await expect(recap).toContainText('sur 18');
  await expect(recap).toContainText('Avenant signé avant la fin du contrat');
  await page.screenshot({ path: testInfo.outputPath('2-prolonger.png') });
  await prolonger.screenshot({ path: testInfo.outputPath('fenetre-prolonger.png') });
  const prolonge = page.waitForResponse(
    (r) => r.request().method() === 'POST' && /\/contract\/renewal$/.test(new URL(r.url()).pathname),
    { timeout: 90_000 },
  );
  await prolonger.getByRole('button', { name: 'Enregistrer la prolongation' }).click();
  expect((await prolonge).status(), 'prolongation').toBe(200);
  await expect(prolonger).toBeHidden();
  await expect(carte).toContainText(`→ ${jjmmaaaa(nouvelleFin)}`, { timeout: 30_000 });
  await expect(carte.getByTestId('historique-contrat')).toContainText(
    `Renouvellement 1 : fin repoussée au ${jjmmaaaa(nouvelleFin)}`,
  );
  await expect(carte).not.toContainText('Que se passe-t-il');
  await page.screenshot({ path: testInfo.outputPath('3-apres-la-prolongation.png') });
  await photoDeLaCarte(page, testInfo.outputPath('carte-3-apres-la-prolongation.png'));

  const prolongee = await lireDans<Fiche>(page, societe, `/api/employees/${salarie.id}`);
  expect(prolongee.contract_type).toBe('CDD');
  expect(prolongee.contract_end_date?.slice(0, 10)).toBe(nouvelleFin);
  expect(prolongee.specificites_paie?.historique_contrat).toMatchObject([
    { evenement: 'renouvellement', rang: 1, nouvelle_fin: nouvelleFin },
  ]);

  // 3. Passer en CDI le lendemain de la nouvelle fin (proposé).
  await carte.getByRole('button', { name: 'Passer en CDI' }).click();
  const cdi = page.getByRole('dialog', { name: 'Passer en CDI' });
  await expect(cdi).toBeVisible();
  await expect(cdi.getByLabel('CDI à partir du')).toHaveValue(debutCdi);
  await expect(cdi).toContainText(`l’ancienneté depuis le ${jjmmaaaa(embauche)} est gardée`);
  const passe = page.waitForResponse(
    (r) => r.request().method() === 'POST' && /\/contract\/cdi$/.test(new URL(r.url()).pathname),
    { timeout: 90_000 },
  );
  await cdi.getByRole('button', { name: 'Enregistrer le passage en CDI' }).click();
  expect((await passe).status(), 'passage en CDI').toBe(200);
  await expect(cdi).toBeHidden();
  await expect(carte).toContainText(`CDI · depuis le ${jjmmaaaa(debutCdi)}`, { timeout: 30_000 });
  await expect(carte.getByTestId('historique-contrat')).toContainText('Passage en CDI');
  await expect(carte.getByRole('button', { name: 'Prolonger le CDD' })).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('4-apres-le-passage-en-cdi.png') });
  await photoDeLaCarte(page, testInfo.outputPath('carte-4-apres-le-passage-en-cdi.png'));

  const enCdi = await lireDans<Fiche>(page, societe, `/api/employees/${salarie.id}`);
  expect(enCdi.contract_type).toBe('CDI');
  expect(enCdi.contract_end_date).toBeNull();
  expect(enCdi.specificites_paie?.historique_contrat?.map((e) => e.evenement)).toEqual([
    'renouvellement',
    'passage_cdi',
  ]);
  expect(enCdi.classification_conventionnelle?.nature_changement).toMatchObject({
    date: debutCdi,
    anciens: { 'S21.G00.41.004': '02' },
  });

  await verifierPageSaine(page, s);
});
