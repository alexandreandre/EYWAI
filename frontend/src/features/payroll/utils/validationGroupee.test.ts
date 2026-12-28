import { describe, expect, it } from 'vitest';

import { ecartAvecMoisPrecedent, type BulletinPourRevue, type LigneDuMois } from './revueDuMois';
import {
  bulletinsAProposer,
  bulletinsChoisis,
  bulletinsEcartes,
  estPretAValider,
  estPretAvecAvertissement,
  libelleBoutonValider,
  libelleEcartes,
  RAISON_CORRECTION_EN_ATTENTE,
  RAISON_NET_NEGATIF,
  RAISON_VERIFICATION_EN_COURS,
  raisonEcarte,
  raisonRienAValider,
  resumeValidationGroupee,
} from './validationGroupee';

function bulletin(overrides: Partial<BulletinPourRevue> = {}): BulletinPourRevue {
  return {
    year: 2026,
    month: 9,
    salaire_brut: 2000,
    net_a_payer: 1500,
    heures_sup: 0,
    status: 'brouillon',
    origine: 'calcule',
    a_recalculer: false,
    warnings: [],
    ...overrides,
  };
}

const PRET: LigneDuMois = { statut: 'success', bulletin: bulletin(), ecart: { fort: false } };

describe('estPretAValider — rien à revoir, pas encore validé', () => {
  it('un bulletin généré, à jour, sans alerte ni écart fort est prêt', () => {
    expect(estPretAValider(PRET)).toBe(true);
  });

  it('jamais un bulletin « À recalculer »', () => {
    expect(estPretAValider({ ...PRET, bulletin: bulletin({ a_recalculer: true }) })).toBe(false);
  });

  it('VALID-PRETS : un simple avertissement ne l’écarte plus', () => {
    expect(estPretAValider({ ...PRET, alertes: ['Mutuelle absente.'] })).toBe(true);
    expect(
      estPretAValider({ ...PRET, bulletin: bulletin({ warnings: ['Mutuelle absente.'], alertes_critiques: [] }) })
    ).toBe(true);
  });

  it('une alerte critique l’écarte toujours, comme un net négatif', () => {
    const critique = bulletin({
      warnings: ['Mutuelle absente.', 'Activité partielle non payée.'],
      alertes_critiques: ['Activité partielle non payée.'],
    });
    expect(estPretAValider({ ...PRET, bulletin: critique })).toBe(false);
    expect(estPretAValider({ ...PRET, bulletin: bulletin({ net_a_payer: -12 }) })).toBe(false);
  });

  it('un écart fort du net l’écarte ; des heures sup élevées seules, non', () => {
    expect(estPretAValider({ ...PRET, ecart: { fort: true, netFort: true } })).toBe(false);
    expect(estPretAValider({ ...PRET, ecart: { fort: true, netFort: false } })).toBe(true);
  });

  it('un écart fort sans détail compte comme celui du net : écarté plutôt que validé', () => {
    expect(estPretAValider({ ...PRET, ecart: { fort: true } })).toBe(false);
  });

  it('ni un bulletin en vérification, ni une correction qui ne trouve plus sa ligne', () => {
    expect(estPretAValider({ ...PRET, bulletin: bulletin({ a_verifier: true }) })).toBe(false);
    expect(estPretAValider({ ...PRET, bulletin: bulletin({ corrections_en_attente: 1 }) })).toBe(false);
  });

  it('ni un bulletin déjà validé, ni un bulletin repris de l’ancien logiciel', () => {
    expect(estPretAValider({ ...PRET, bulletin: bulletin({ status: 'valide' }) })).toBe(false);
    expect(estPretAValider({ ...PRET, bulletin: bulletin({ origine: 'importe' }) })).toBe(false);
  });

  it('ni une ligne sans bulletin, en échec ou en cours de génération', () => {
    expect(estPretAValider({ statut: 'idle' })).toBe(false);
    expect(estPretAValider({ statut: 'error' })).toBe(false);
    expect(estPretAValider({ statut: 'loading', bulletin: bulletin() })).toBe(false);
  });
});

describe('libelleBoutonValider', () => {
  it('dit combien de bulletins sont prêts', () => {
    expect(libelleBoutonValider(22)).toBe('Valider les bulletins prêts (22)');
  });
});

describe('resumeValidationGroupee — un succès se confirme, un refus dit où corriger', () => {
  const noms = { 'ps-1': 'Jeanne Essai', 'ps-2': 'Paul Essai', 'ps-3': 'Lou Essai' };

  it('tout validé', () => {
    expect(resumeValidationGroupee({ valides: ['ps-1', 'ps-2'], refus: [] }, noms)).toEqual({
      titre: '2 bulletins validés.',
      refus: [],
      valides: ['Jeanne Essai', 'Paul Essai'],
    });
    expect(resumeValidationGroupee({ valides: ['ps-1'], refus: [] }, noms).titre).toBe(
      '1 bulletin validé.'
    );
  });

  it('des refus, nommés avec leur raison et leur bulletin', () => {
    const resume = resumeValidationGroupee(
      {
        valides: ['ps-1'],
        refus: [{ payslip_id: 'ps-2', raison: 'Alerte à acquitter dans le bulletin : net +14 %.' }],
      },
      noms
    );
    expect(resume.titre).toBe('1 bulletin validé, 1 refusé : ouvrez-le pour corriger.');
    expect(resume.refus).toEqual([
      {
        payslipId: 'ps-2',
        nom: 'Paul Essai',
        raison: 'Alerte à acquitter dans le bulletin : net +14 %.',
      },
    ]);
  });

  it('les validés sont nommés comme les refusés', () => {
    const resume = resumeValidationGroupee(
      {
        valides: ['ps-1', 'ps-3', 'inconnu'],
        refus: [{ payslip_id: 'ps-2', raison: 'La mutuelle a changé.' }],
      },
      noms
    );
    expect(resume.valides).toEqual(['Jeanne Essai', 'Lou Essai', 'Bulletin inconnu']);
    expect(resume.refus.map((r) => r.nom)).toEqual(['Paul Essai']);
  });

  it('rien validé', () => {
    const resume = resumeValidationGroupee(
      {
        valides: [],
        refus: [
          { payslip_id: 'ps-2', raison: 'La mutuelle a changé.' },
          { payslip_id: 'inconnu', raison: 'Bulletin introuvable.' },
        ],
      },
      noms
    );
    expect(resume.titre).toBe('Aucun bulletin validé, 2 refusés : ouvrez-les pour corriger.');
    expect(resume.refus[1]?.nom).toBe('Bulletin inconnu');
  });
});

describe('estPretAValider après acquittement', () => {
  it('un bulletin dont l’écart fort a été acquitté est de nouveau prêt', () => {
    const precedent: BulletinPourRevue = { year: 2026, month: 8, net_a_payer: 1500 };
    const b: BulletinPourRevue = {
      year: 2026,
      month: 9,
      net_a_payer: 1800,
      status: 'brouillon',
      origine: 'calcule',
      a_recalculer: false,
      alertes_acquittees: ['R03'],
    };
    const ecart = ecartAvecMoisPrecedent(b, precedent);
    expect(estPretAValider({ statut: 'success', bulletin: b, ecart })).toBe(true);
    expect(
      estPretAValider({ statut: 'success', bulletin: { ...b, alertes_acquittees: [] }, ecart: ecartAvecMoisPrecedent({ ...b, alertes_acquittees: [] }, precedent) })
    ).toBe(false);
  });
});

describe('raisonRienAValider — le bouton grisé dit pourquoi', () => {
  const lignes = (...l: LigneDuMois[]) => l;

  it('pendant le chargement du mois', () => {
    expect(raisonRienAValider([], true)).toBe('Chargement des bulletins du mois…');
  });

  it('compte ce qui reste à revoir et à générer', () => {
    const ecarte: LigneDuMois = { statut: 'success', bulletin: bulletin(), ecart: { fort: true, netFort: true } };
    const aGenerer: LigneDuMois = { statut: 'idle' };
    const enEchec: LigneDuMois = { statut: 'error' };
    expect(raisonRienAValider(lignes(ecarte, ecarte, aGenerer, enEchec), false)).toBe(
      'Aucun bulletin prêt à valider : 2 écartés, 2 à générer.',
    );
  });

  it('dit quand tout est déjà validé', () => {
    const valide: LigneDuMois = { statut: 'success', bulletin: bulletin({ status: 'valide' }) };
    const repris: LigneDuMois = { statut: 'success', bulletin: bulletin({ origine: 'importe' }) };
    const horsPaie: LigneDuMois = { statut: 'unavailable' };
    expect(raisonRienAValider(lignes(valide, repris, horsPaie), false)).toBe(
      'Tous les bulletins du mois sont validés.',
    );
  });

  it('sans aucun bulletin attendu ce mois-ci', () => {
    expect(raisonRienAValider(lignes({ statut: 'unavailable' }), false)).toBe(
      'Aucun bulletin attendu ce mois-ci.',
    );
  });

  it('un seul bulletin écarté, au singulier', () => {
    const aRecalculer: LigneDuMois = { statut: 'success', bulletin: bulletin({ a_recalculer: true }) };
    expect(raisonRienAValider(lignes(aRecalculer), false)).toBe('Aucun bulletin prêt à valider : 1 écarté.');
  });
});

describe('raisonEcarte — tout bulletin écarté est nommé avec sa raison (VALID-PRETS)', () => {
  it('un bulletin prêt, avec ou sans avertissement, n’a pas de raison', () => {
    expect(raisonEcarte(PRET)).toBeNull();
    expect(raisonEcarte({ ...PRET, alertes: ['Mutuelle absente.'] })).toBeNull();
  });

  it('l’alerte critique est citée', () => {
    const b = bulletin({ alertes_critiques: ['Activité partielle non payée.'] });
    expect(raisonEcarte({ ...PRET, bulletin: b })).toBe('Alerte critique : Activité partielle non payée.');
  });

  it('à recalculer : ce qui a changé, dit par le serveur', () => {
    const b = bulletin({ a_recalculer: true, raison_a_recalculer: 'La mutuelle a changé depuis le calcul.' });
    expect(raisonEcarte({ ...PRET, bulletin: b })).toBe('La mutuelle a changé depuis le calcul.');
  });

  it('vérification, correction en attente, net négatif, écart du net', () => {
    expect(raisonEcarte({ ...PRET, bulletin: bulletin({ a_verifier: true }) })).toBe(RAISON_VERIFICATION_EN_COURS);
    expect(raisonEcarte({ ...PRET, bulletin: bulletin({ corrections_en_attente: 2 }) })).toBe(
      RAISON_CORRECTION_EN_ATTENTE
    );
    expect(raisonEcarte({ ...PRET, bulletin: bulletin({ net_a_payer: -3 }) })).toBe(RAISON_NET_NEGATIF);
    expect(
      raisonEcarte({ ...PRET, ecart: { fort: true, netFort: true, raisonNet: 'Net +14 % sur septembre' } })
    ).toBe('Net +14 % sur septembre : ouvrez le bulletin et acquittez l’écart s’il est juste.');
  });

  it('rien pour un validé, un repris ou une ligne sans bulletin', () => {
    const critique = { alertes_critiques: ['x'] };
    expect(raisonEcarte({ ...PRET, bulletin: bulletin({ ...critique, status: 'valide' }) })).toBeNull();
    expect(raisonEcarte({ ...PRET, bulletin: bulletin({ ...critique, origine: 'importe' }) })).toBeNull();
    expect(raisonEcarte({ statut: 'idle' })).toBeNull();
  });
});

describe('bulletinsEcartes et avertissements', () => {
  it('nomme chaque écarté, dans l’ordre de la liste, sans les prêts', () => {
    const ecartes = bulletinsEcartes([
      { ...PRET, payslipId: 'ps-1', nom: 'Jeanne Essai' },
      { ...PRET, bulletin: bulletin({ alertes_critiques: ['Barème manquant.'] }), payslipId: 'ps-2', nom: 'Paul Essai' },
      { ...PRET, alertes: ['Mutuelle absente.'], payslipId: 'ps-3', nom: 'Lou Essai' },
      { ...PRET, bulletin: bulletin({ a_verifier: true }), payslipId: 'ps-4', nom: 'Max Essai' },
    ]);
    expect(ecartes).toEqual([
      { payslipId: 'ps-2', nom: 'Paul Essai', raison: 'Alerte critique : Barème manquant.' },
      { payslipId: 'ps-4', nom: 'Max Essai', raison: RAISON_VERIFICATION_EN_COURS },
    ]);
  });

  it('l’alerte critique mène à l’écran qui la corrige', () => {
    const [ecarte] = bulletinsEcartes([
      {
        ...PRET,
        bulletin: bulletin({
          year: 2026,
          month: 10,
          alertes_critiques: ['Heures non saisies.'],
          codes_des_alertes: { 'Heures non saisies.': 'mi_temps_therapeutique_sans_saisie' },
        }),
        payslipId: 'ps-1',
        nom: 'Jeanne Essai',
        employeeId: 'e1',
      },
    ]);
    expect(ecarte.lien?.href).toBe('/employees/e1?tab=calendrier&month=2026-10');
  });

  it('un prêt avec un avertissement est compté à part', () => {
    expect(estPretAvecAvertissement(PRET)).toBe(false);
    expect(estPretAvecAvertissement({ ...PRET, alertes: ['Mutuelle absente.'] })).toBe(true);
    expect(estPretAvecAvertissement({ ...PRET, ecart: { fort: true, netFort: false } })).toBe(true);
    expect(estPretAvecAvertissement({ ...PRET, bulletin: bulletin({ alertes_critiques: ['x'] }) })).toBe(false);
  });

  it('le lien sous le bouton', () => {
    expect(libelleEcartes(1)).toBe('1 bulletin écarté : voir pourquoi');
    expect(libelleEcartes(3)).toBe('3 bulletins écartés : voir pourquoi');
  });
});

describe('choix des bulletins dans la confirmation', () => {
  const noms = { a: 'DUPRÉ Zoé', b: 'MARTIN Ali', c: 'DUPRÉ Bob' };

  it('laisse en brouillon les bulletins décochés', () => {
    expect(bulletinsChoisis(['a', 'b', 'c'], new Set(['b']))).toEqual(['a', 'c']);
    expect(bulletinsChoisis(['a'], new Set())).toEqual(['a']);
    expect(bulletinsChoisis(['a'], new Set(['a']))).toEqual([]);
  });

  it('garde l’ordre de la liste et cherche sans accent, les mots dans tout ordre', () => {
    const ids = ['a', 'b', 'c'];
    expect(bulletinsAProposer(ids, noms, '').map((x) => x.id)).toEqual(['a', 'b', 'c']);
    expect(bulletinsAProposer(ids, noms, 'dupre').map((x) => x.id)).toEqual(['a', 'c']);
    expect(bulletinsAProposer(ids, noms, 'zoe DUPRE').map((x) => x.id)).toEqual(['a']);
    expect(bulletinsAProposer(ids, noms, 'inconnu')).toEqual([]);
  });

  it('nomme un bulletin sans nom connu', () => {
    expect(bulletinsAProposer(['z'], noms, '')).toEqual([{ id: 'z', nom: 'Bulletin inconnu' }]);
  });
});
