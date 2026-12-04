import { describe, expect, it } from 'vitest';

import type { FormulePrevoyance } from '@/api/prevoyanceFormules';
import {
  aAttribuerDOffice,
  cadreDeLaPrevoyance,
  decisionDOffice,
  formuleDeLAutreCategorie,
  formuleDOffice,
  horsDeLaPrevoyance,
  formulesPourLeStatut,
  libelleCategorie,
  lignesDeLaFormule,
  lignesModifiees,
  messageFichesAMettreAJour,
  messageAttribueeDOffice,
  messageFichesMisesAJour,
  messageFormuleAChoisir,
  messageFormuleAutreCategorie,
  messageSansPrevoyance,
} from '@/features/employees/utils/formulesPrevoyance';
import { lignePrevoyanceSchema } from '@/features/employees/utils/prevoyanceSchema';

const TA = { libelle: 'Prévoyance TA', salarial: 0.005, patronal: 0.007, forfait_social: 0.08 };
const TB = { ...TA, libelle: 'Prévoyance TB', base: 'tranche_2' as const };
const formule = (id: string, statut_categoriel: FormulePrevoyance['statut_categoriel'], is_active = true): FormulePrevoyance => ({
  id,
  company_id: 'c1',
  libelle: id,
  statut_categoriel,
  lignes: [TA, TB],
  is_active,
});

describe('formules de prévoyance sur la fiche', () => {
  it('propose les formules de la catégorie du salarié, actives', () => {
    const toutes = [formule('cadres', 'cadre'), formule('non-cadres', 'non_cadre'), formule('tous', 'tous'), formule('vieille', 'tous', false)];
    expect(formulesPourLeStatut(toutes, true).map((f) => f.id)).toEqual(['cadres', 'tous']);
    expect(formulesPourLeStatut(toutes, false).map((f) => f.id)).toEqual(['non-cadres', 'tous']);
  });

  it('copie les lignes, numérotées, avec leur base', () => {
    const lignes = lignesDeLaFormule(formule('f1', 'cadre'));
    expect(lignes.map((l) => l.id)).toEqual(['prevoyance_1', 'prevoyance_2']);
    expect(lignes[1]).toMatchObject({ base: 'tranche_2', salarial: 0.005 });
    lignes[0].salarial = 1;
    expect(formule('f1', 'cadre').lignes[0].salarial).toBe(0.005);
  });

  it('met à 0 un taux absent de la formule, que la fiche accepte alors', () => {
    // Formule des cadres de MAJI (02/11) : lignes reprises sans forfait social.
    const sansForfait = {
      ...formule('f2', 'cadre'),
      lignes: [{ libelle: 'Prévoyance cadre APICIL TA', patronal: 0.0169, salarial: 0, base: 'brut_plafonne' as const }],
    } as unknown as FormulePrevoyance;
    const [ligne] = lignesDeLaFormule(sansForfait);
    expect(ligne).toMatchObject({ salarial: 0, patronal: 0.0169, forfait_social: 0, base: 'brut_plafonne' });
    expect(lignePrevoyanceSchema.safeParse(ligne).success).toBe(true);
    expect(lignesModifiees([ligne], sansForfait)).toBe(false);
  });

  it('voit des lignes modifiées depuis la formule', () => {
    const f = formule('f1', 'cadre');
    expect(lignesModifiees(lignesDeLaFormule(f), f)).toBe(false);
    expect(lignesModifiees([{ ...TA, id: 'x', base: 'brut_plafonne' }, { ...TB, id: 'y' }], f)).toBe(false);
    expect(lignesModifiees([{ ...TA, id: 'x', patronal: 0.008 }, { ...TB, id: 'y' }], f)).toBe(true);
    expect(lignesModifiees([{ ...TA, id: 'x' }], f)).toBe(true);
  });

  it('accorde les messages au nombre de fiches', () => {
    expect(messageFichesAMettreAJour(1)).toBe('1 fiche a encore les anciennes lignes de cette formule.');
    expect(messageFichesAMettreAJour(3)).toBe('3 fiches ont encore les anciennes lignes de cette formule.');
    expect(messageFichesMisesAJour(0)).toBe('Aucune fiche à mettre à jour.');
    expect(messageFichesMisesAJour(1)).toBe('1 fiche mise à jour : ses brouillons sont à recalculer.');
    expect(messageFichesMisesAJour(4)).toBe('4 fiches mises à jour : leurs brouillons sont à recalculer.');
  });

  it('nomme la catégorie', () => {
    expect(libelleCategorie('cadre')).toBe('Cadres');
    expect(libelleCategorie('non_cadre')).toBe('Non-cadres');
    expect(libelleCategorie('tous')).toBe('Tous les salariés');
  });
});

describe("prévoyance attribuée d'office selon le statut (04/12/2026)", () => {
  const nc = { ...formule('nc', 'non_cadre'), libelle: 'Prévoyance non-cadre' };
  const ncB = formule('nc_b', 'non_cadre');
  const ca = { ...formule('ca', 'cadre'), libelle: 'Prévoyance cadre' };
  const tous = formule('tous', 'tous');
  const creation = { creation: true, premierPassage: true };
  const changement = { creation: false, premierPassage: false };

  it('attribue la seule formule de la catégorie, ou celle marquée par défaut', () => {
    expect(formuleDOffice([nc, ca], false)?.id).toBe('nc');
    expect(formuleDOffice([nc, ca], true)?.id).toBe('ca');
    expect(formuleDOffice([nc, ncB], false)).toBeNull();
    expect(formuleDOffice([nc, { ...ncB, par_defaut: true }], false)?.id).toBe('nc_b');
    expect(formuleDOffice([tous, ca], true)?.id).toBe('ca');
    expect(formuleDOffice([tous, ca], false)?.id).toBe('tous');
  });

  it('à la création, pose la formule même si les valeurs de la société ont décoché', () => {
    expect(decisionDOffice({ adhesion: false }, [nc, ca], false, creation)).toEqual({ poser: nc });
    expect(decisionDOffice({ adhesion: true, lignes_specifiques: [] }, [nc, ca], false, creation)).toEqual({ poser: nc });
  });

  it('une prévoyance décochée par la RH reste décochée', () => {
    const decochee = { adhesion: false, attribuee_d_office: false };
    expect(decisionDOffice(decochee, [nc, ca], true, changement)).toBeNull();
    expect(decisionDOffice(decochee, [nc, ca], false, { creation: true, premierPassage: false })).toBeNull();
  });

  it('au changement de statut, la formule de la nouvelle catégorie remplace celle posée d’office', () => {
    const posee = { adhesion: true, formule_id: 'nc', attribuee_d_office: true, lignes_specifiques: lignesDeLaFormule(nc) };
    expect(decisionDOffice(posee, [nc, ca], true, changement)).toEqual({ poser: ca });
    expect(decisionDOffice(posee, [nc, ca], false, changement)).toBeNull();
  });

  it('une formule de l’autre catégorie choisie à la main est remplacée, des lignes saisies restent', () => {
    const choisie = { adhesion: true, formule_id: 'nc', attribuee_d_office: false, lignes_specifiques: lignesDeLaFormule(nc) };
    expect(decisionDOffice(choisie, [nc, ca], true, changement)).toEqual({ poser: ca });
    const saisies = { adhesion: true, formule_id: null, lignes_specifiques: [TA] };
    expect(decisionDOffice(saisies, [nc, ca], true, changement)).toBeNull();
  });

  it('sans formule d’office pour la nouvelle catégorie, l’ancienne reste et l’écran le dit', () => {
    const posee = { adhesion: true, formule_id: 'nc', attribuee_d_office: true, lignes_specifiques: lignesDeLaFormule(nc) };
    expect(decisionDOffice(posee, [nc], true, changement)).toBeNull();
    expect(decisionDOffice({ ...posee, attribuee_d_office: false }, [nc, ca, { ...ca, id: 'ca2' }], true, changement)).toBeNull();
    expect(formuleDeLAutreCategorie(nc, true)).toBe(true);
    expect(formuleDeLAutreCategorie(nc, false)).toBe(false);
    expect(formuleDeLAutreCategorie(tous, true)).toBe(false);
    expect(messageFormuleAutreCategorie(false, ca, { formulesDeLaCategorie: 1, statutCadre: false })).toBe(
      'La formule cadre « Prévoyance cadre » reste posée alors que ce salarié relève de la prévoyance non-cadre : choisissez la formule non-cadre ci-dessous.',
    );
    expect(messageFormuleAutreCategorie(true, nc, { formulesDeLaCategorie: 0, statutCadre: true })).toBe(
      "La formule non-cadre « Prévoyance non-cadre » reste posée alors que ce salarié relève de la prévoyance cadre : la société n'a pas de formule cadre : saisissez les lignes de son contrat, ou créez la formule dans Mon entreprise.",
    );
    // Forfait jours non-cadre de la plasturgie (5 fiches de Mont Blanc Composite) : rien n'est tranché.
    expect(messageFormuleAutreCategorie(false, ca, { formulesDeLaCategorie: 1, statutCadre: true })).toBe(
      'La formule cadre « Prévoyance cadre » reste posée alors que sa classification le dit non-cadre (statut cadre) : gardez-la si son contrat de prévoyance est bien le contrat cadre ; sinon choisissez la formule non-cadre ci-dessous.',
    );
  });

  it('stagiaire ou mandataire : rien d’office, celle que Martine avait posée s’en va', () => {
    const posee = { adhesion: true, formule_id: 'nc', attribuee_d_office: true, lignes_specifiques: lignesDeLaFormule(nc) };
    expect(decisionDOffice(posee, [nc, ca], false, { ...changement, hors: true })).toEqual({ retirer: true });
    expect(decisionDOffice({ ...posee, attribuee_d_office: false }, [nc, ca], false, { ...changement, hors: true })).toBeNull();
    expect(decisionDOffice({ adhesion: false }, [nc, ca], false, { ...creation, hors: true })).toBeNull();
  });

  it('le dit en clair sous la case', () => {
    expect(messageAttribueeDOffice(false, nc)).toBe(
      "Prévoyance non-cadre attribuée d'office selon le statut (formule « Prévoyance non-cadre »). Décochez si le salarié n'en relève pas.",
    );
    expect(messageSansPrevoyance(true, ca)).toContain('la formule « Prévoyance cadre » pour les cadres');
    expect(messageFormuleAChoisir(false)).toContain('Plusieurs formules non-cadres');
  });

  it('aAttribuerDOffice suit la règle du serveur', () => {
    expect(aAttribuerDOffice(undefined, [nc], false)).toBe(true);
    expect(aAttribuerDOffice({ adhesion: false }, [nc], false)).toBe(false);
    expect(aAttribuerDOffice({ adhesion: true, lignes_specifiques: [TA] }, [nc], false)).toBe(false);
  });
});

describe('catégorie de prévoyance : la même que le serveur (relecture du 04/12/2026)', () => {
  // Mêmes cas que `tests/unit/prevoyance_formules/test_d_office.py::test_categorie_comme_l_ecran`.
  const cas: Array<[string, Parameters<typeof cadreDeLaPrevoyance>[0], boolean, boolean]> = [
    ['cadre', { statut: 'Cadre' }, true, false],
    ['non-cadre', { statut: 'Non-Cadre' }, false, false],
    ['cadre au forfait', { statut: 'Cadre au forfait jour' }, true, false],
    ['statut cadre, classification non-cadre', { statut: 'Cadre', classification_conventionnelle: { statut_categoriel: 'Non-Cadre' } }, false, false],
    ['statut cadre, classification cadre', { statut: 'Cadre', classification_conventionnelle: { statut_categoriel: 'Cadre' } }, true, false],
    ['mandataire social', { statut: 'Cadre', specificites_paie: { is_mandataire_social: true } }, false, true],
    ['contrat de mandat social', { statut: 'Cadre', contract_type: 'Mandat social' }, false, true],
    ['stagiaire', { statut: 'Non-Cadre', contract_type: 'Stage' }, false, true],
  ];
  it.each(cas)('%s', (_nom, fiche, cadre, hors) => {
    expect(cadreDeLaPrevoyance(fiche)).toBe(cadre);
    expect(horsDeLaPrevoyance(fiche)).toBe(hors);
  });
});
