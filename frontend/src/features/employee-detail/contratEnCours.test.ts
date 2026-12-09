import { describe, expect, it } from 'vitest';

import {
  debutDuCdi,
  dureeDuContrat,
  etatDuContrat,
  historiqueComplet,
  libelleDuree,
  libelleFinDans,
  lignesDeLHistorique,
  nombreDeRenouvellements,
  plafondEnMois,
  recapPassageCdi,
  recapProlongation,
} from './contratEnCours';

const cdd = (champs: Record<string, unknown> = {}) => ({
  contract_type: 'CDD',
  hire_date: '2026-09-21',
  contract_end_date: '2026-12-23',
  employment_status: 'actif',
  specificites_paie: {},
  classification_conventionnelle: {},
  ...champs,
});

const renouvele = (n: number) => ({
  historique_contrat: Array.from({ length: n }, (_, i) => ({ evenement: 'renouvellement', rang: i + 1 })),
});

describe('durée du contrat (mêmes cas que le serveur)', () => {
  it('compte le dernier jour', () => {
    expect(dureeDuContrat('2026-09-21', '2027-03-31')).toEqual({ mois: 6, jours: 11 });
    expect(dureeDuContrat('2026-09-21', '2026-12-23')).toEqual({ mois: 3, jours: 3 });
    expect(dureeDuContrat('2026-01-01', '2026-12-31')).toEqual({ mois: 12, jours: 0 });
    expect(dureeDuContrat('2026-11-02', '2027-06-30')).toEqual({ mois: 7, jours: 29 });
  });
  it('se lit en mots', () => {
    expect(libelleDuree({ mois: 6, jours: 11 })).toBe('6 mois et 11 jours');
    expect(libelleDuree({ mois: 12, jours: 0 })).toBe('12 mois');
    expect(libelleDuree({ mois: 3, jours: 1 })).toBe('3 mois et 1 jour');
  });
  it('a un plafond selon le motif', () => {
    expect(plafondEnMois('')).toBe(18);
    expect(plafondEnMois('13')).toBe(24);
    expect(plafondEnMois('03')).toBeNull();
  });
});

describe('état de la carte : la décision à prendre', () => {
  it('pose la question à 30 jours de la fin, pas avant', () => {
    expect(etatDuContrat(cdd(), '2026-12-09')).toEqual({ genre: 'cdd', fin: '2026-12-23', jours: 14, alerte: 'proche' });
    expect(etatDuContrat(cdd(), '2026-11-23').alerte).toBe('proche');
    expect(etatDuContrat(cdd(), '2026-11-22').alerte).toBe('aucune');
  });
  it('passe en rouge le lendemain de la fin', () => {
    expect(etatDuContrat(cdd(), '2026-12-23').alerte).toBe('proche');
    expect(etatDuContrat(cdd(), '2026-12-24').alerte).toBe('depassee');
  });
  it('un CDI, un départ, un salarié parti, un autre contrat', () => {
    expect(etatDuContrat(cdd({ contract_type: 'CDI', contract_end_date: null }), '2026-12-09').genre).toBe('cdi');
    expect(etatDuContrat(cdd({ employment_status: 'en_sortie' }), '2026-12-09').genre).toBe('en_sortie');
    expect(etatDuContrat(cdd({ employment_status: 'parti' }), '2026-12-09').genre).toBe('parti');
    expect(etatDuContrat(cdd({ contract_type: 'Apprentissage' }), '2026-12-09').genre).toBe('autre');
  });
  it('dit les jours restants', () => {
    expect(libelleFinDans(14)).toBe('Fin dans 14 jours');
    expect(libelleFinDans(1)).toBe('Fin dans 1 jour');
    expect(libelleFinDans(0)).toBe('Fin aujourd’hui');
    expect(libelleFinDans(-2)).toBe('Fin dépassée');
  });
  it('date le CDI au passage noté', () => {
    expect(debutDuCdi(cdd({ specificites_paie: { historique_contrat: [{ evenement: 'passage_cdi', date_effet: '2026-12-24' }] } }))).toBe('2026-12-24');
    expect(debutDuCdi(cdd())).toBe('2026-09-21');
  });
});

describe('Prolonger le CDD : le récapitulatif', () => {
  it('renouvellement 1 sur 2, durée, sans avertissement', () => {
    expect(recapProlongation(cdd(), '2027-03-31', '2026-12-15')).toEqual({
      refus: null,
      avertissements: [],
      rang: 1,
      duree: { mois: 6, jours: 11 },
      plafond: 18,
    });
  });
  it('refuse une fin qui n’est pas après l’actuelle (c’est une correction)', () => {
    expect(recapProlongation(cdd(), '2026-12-23', '2026-12-15').refus).toContain('Corriger');
  });
  it('refuse un CDI, un CDD sans fin, un départ en cours', () => {
    expect(recapProlongation(cdd({ contract_type: 'CDI' }), '2027-03-31', '2026-12-15').refus).toContain('Seul un CDD');
    expect(recapProlongation(cdd({ contract_end_date: null }), '2027-03-31', '2026-12-15').refus).toContain('sans date de fin');
    expect(recapProlongation(cdd({ employment_status: 'en_sortie' }), '2027-03-31', '2026-12-15').refus).toContain('départ est en cours');
  });
  it('avertit au 3e renouvellement et au-delà de 18 mois, sans bloquer', () => {
    const troisieme = recapProlongation(cdd({ specificites_paie: renouvele(2) }), '2027-03-31', '2026-12-15');
    expect(troisieme.refus).toBeNull();
    expect(troisieme.rang).toBe(3);
    expect(troisieme.avertissements[0]).toContain('3e renouvellement');
    expect(recapProlongation(cdd(), '2028-03-21', '2026-12-15').avertissements[0]).toContain('18 mois');
    expect(recapProlongation(cdd(), '2028-03-20', '2026-12-15').avertissements).toEqual([]);
  });
  it('lit le plafond du motif repris', () => {
    const attente = cdd({ specificites_paie: { dsn_reprise: { motif_recours: '13' } } });
    expect(recapProlongation(attente, '2028-03-21', '2026-12-15').avertissements).toEqual([]);
  });
  it('un avenant daté après la fin : le contrat est devenu un CDI', () => {
    const recap = recapProlongation(cdd(), '2027-03-31', '2026-12-28');
    expect(recap.refus).toBeNull();
    expect(recap.avertissements[0]).toContain('L1243-11');
    expect(recap.avertissements[0]).toContain('24/12/2026');
  });
});

describe('Passer en CDI', () => {
  it('le lendemain de la fin, ou avant : rien à dire', () => {
    expect(recapPassageCdi(cdd(), '2026-12-24').avertissements).toEqual([]);
    expect(recapPassageCdi(cdd(), '2026-12-01').refus).toBeNull();
  });
  it('refuse un CDI, un autre contrat, une date avant le début', () => {
    expect(recapPassageCdi(cdd({ contract_type: 'CDI' }), '2027-01-01').refus).toBe('Le contrat est déjà un CDI.');
    expect(recapPassageCdi(cdd({ contract_type: 'Apprentissage' }), '2027-01-01').refus).toContain('Seul un CDD');
    expect(recapPassageCdi(cdd(), '2026-09-21').refus).toContain('après le début du CDD');
  });
  it('après une coupure : avertit et renvoie au nouveau contrat', () => {
    const recap = recapPassageCdi(cdd(), '2027-01-04');
    expect(recap.refus).toBeNull();
    expect(recap.avertissements[0]).toContain('24/12/2026');
    expect(recap.avertissements[0]).toContain('Nouveau contrat');
  });
});

describe('renouvellement fait avant Martine (fin de l’ancienne DSN, mêmes cas que le serveur)', () => {
  const repris = { dsn_reprise: { motif_recours: '02', date_fin_contrat: '31102026' } };

  it('compte un renouvellement quand la fiche porte une fin plus tardive', () => {
    const fiche = cdd({ specificites_paie: repris });
    expect(historiqueComplet(fiche)).toEqual([
      {
        evenement: 'renouvellement',
        rang: 1,
        avant_martine: true,
        date_avenant: null,
        ancienne_fin: '2026-10-31',
        nouvelle_fin: '2026-12-23',
      },
    ]);
    expect(recapProlongation(fiche, '2027-12-27', '2026-12-15').rang).toBe(2);
  });

  it('le troisième est signalé', () => {
    const fiche = cdd({
      contract_end_date: '2027-03-31',
      specificites_paie: {
        ...repris,
        historique_contrat: [{ evenement: 'renouvellement', rang: 1, ancienne_fin: '2026-12-23', nouvelle_fin: '2027-03-31' }],
      },
    });
    const recap = recapProlongation(fiche, '2027-06-30', '2027-03-01');
    expect(recap.rang).toBe(3);
    expect(recap.avertissements[0]).toContain('3e renouvellement');
  });

  it('noté une fois écrit, il n’est plus compté deux fois', () => {
    const fiche = cdd({
      contract_end_date: '2027-12-27',
      specificites_paie: {
        ...repris,
        historique_contrat: [
          { evenement: 'renouvellement', rang: 1, avant_martine: true, ancienne_fin: '2026-10-31', nouvelle_fin: '2026-12-23' },
          { evenement: 'renouvellement', rang: 2, ancienne_fin: '2026-12-23', nouvelle_fin: '2027-12-27' },
        ],
      },
    });
    expect(nombreDeRenouvellements(fiche)).toBe(2);
  });

  it('une fin ISO se lit aussi', () => {
    expect(nombreDeRenouvellements(cdd({ specificites_paie: { dsn_reprise: { date_fin_contrat: '2026-10-31' } } }))).toBe(1);
  });

  it.each([
    [{ specificites_paie: { dsn_reprise: { date_fin_contrat: '23122026' } } }],
    [{ specificites_paie: { dsn_reprise: { date_fin_contrat: '31012027' } } }],
    [{ specificites_paie: { dsn_reprise: { date_fin_contrat: '31082026' } } }],
    [{ specificites_paie: { dsn_reprise: { date_fin_contrat: 'illisible' } } }],
    [{ specificites_paie: repris, contract_type: 'Apprentissage' }],
    [{ specificites_paie: repris, contract_type: 'CDI', contract_end_date: null }],
  ])('rien n’est déduit hors de ce cas (%#)', (champs) => {
    expect(historiqueComplet(cdd(champs))).toEqual([]);
  });

  it('l’historique de la carte le dit', () => {
    expect(lignesDeLHistorique(cdd({ specificites_paie: repris })).map((l) => [l.date, l.texte])).toEqual([
      ['2026-09-21', 'Début du CDD, fin prévue le 31/10/2026'],
      ['', 'Renouvellement 1, fait avant Martine : fin repoussée du 31/10/2026 au 23/12/2026'],
    ]);
  });
});
