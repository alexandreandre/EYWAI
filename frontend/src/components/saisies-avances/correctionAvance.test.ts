// « Modifier » et « Annuler l'avance » sur l'écran des avances (lot AV1, 02/12/2026),
// rendus sans navigateur (vitest en environnement node, sans bibliothèque DOM) :
// boutons grisés avec leur raison, filtres, confirmation. Données fictives.
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import type { SalaryAdvance } from '@/api/saisiesAvances';

vi.mock('@/api/saisiesAvances', () => ({
  updateSalaryAdvance: vi.fn(),
  cancelSalaryAdvance: vi.fn(),
}));

import { EmployeeSalaryAdvanceStatusBadge } from '@/components/employee-salary-advances/EmployeeSalaryAdvanceStatusBadge';
import { getStatusBadgeConfig } from '@/lib/employeeSalaryAdvancesUtils';
import {
  ActionsCorrectionAvance,
  ContenuAnnulerAvance,
  FormulaireModifierAvance,
} from './AvanceCorrection';
import {
  changementsAvance,
  descriptionAnnulation,
  etatAnnuler,
  etatModifier,
  filtrerAvances,
  indiceVerrou,
  libelleStatutAvance,
  messageDErreur,
  moisDeVersement,
  phraseBrouillons,
  refusMontant,
  dateLocaleDuJour,
  dateProposeeDuVersement,
  estDUnMoisPasse,
  anneeEtMois,
  phraseBulletinDuVersement,
  phraseApresLeGeste,
} from './correctionAvance';

const FIGEE =
  "Déjà retenue sur le bulletin validé d'octobre 2026 (300,00 €) : ce geste ne modifie pas un bulletin validé. L'écart se corrige sur le bulletin du mois suivant, ou en régénérant d'abord ce bulletin (tant qu'il n'est pas remis au salarié, il repasse en brouillon).";

const AVANCE: SalaryAdvance = {
  id: 'avance-1',
  company_id: 'societe-exemple',
  employee_id: 'salarie-exemple',
  employee_name: 'Prénom Fictif',
  advance_type: 'acompte_salaire',
  requested_amount: 1027.44,
  approved_amount: 1027.44,
  requested_date: '2026-10-14',
  payment_date: '2026-10-14',
  status: 'paid',
  repayment_mode: 'single',
  repayment_months: 1,
  remaining_amount: 1027.44,
  approved_at: '2026-12-02T14:55:15',
  created_at: '2026-12-02T14:55:15',
  updated_at: '2026-12-02T14:55:15',
  date_de_versement: '2026-10-14',
  nb_versements: 1,
  retenues_brouillon: [],
  motif_non_modifiable: null,
  motif_non_annulable: null,
};

function avance(champs: Partial<SalaryAdvance>): SalaryAdvance {
  return { ...AVANCE, ...champs };
}

function rendu(element: Parameters<typeof renderToStaticMarkup>[0]): string {
  // Les apostrophes sortent échappées (&#x27;) : on les remet pour lire le texte.
  return renderToStaticMarkup(element).replace(/&#x27;/g, "'");
}

describe('statut et filtres', () => {
  it('une avance accordée puis annulée dit « Annulée », une demande refusée « Refusée »', () => {
    expect(libelleStatutAvance(avance({ status: 'rejected' }))).toBe('Annulée');
    expect(
      libelleStatutAvance(avance({ status: 'rejected', approved_at: undefined, approved_amount: undefined }))
    ).toBe('Refusée');
    expect(libelleStatutAvance(avance({ status: 'approved' }))).toBe('À verser');
  });

  it('une avance de reprise annulée (sans accord écrit) dit « Annulée », par son motif', () => {
    const reprise = avance({
      status: 'rejected',
      approved_at: undefined,
      approved_amount: undefined,
      rejection_reason: "Annulée par la RH : Remboursée chez l'ancien logiciel",
    });
    expect(libelleStatutAvance(reprise)).toBe('Annulée');
  });

  it('fiche et espace salarié : même règle, plus de « Rejetée »', () => {
    const refusee = avance({ status: 'rejected', approved_at: undefined, approved_amount: undefined });
    expect(getStatusBadgeConfig('rejected', refusee).label).toBe('Refusée');
    expect(getStatusBadgeConfig('rejected', avance({ status: 'rejected' })).label).toBe('Annulée');
    expect(getStatusBadgeConfig('rejected').label).toBe('Annulée ou refusée');
    const html = rendu(
      createElement(EmployeeSalaryAdvanceStatusBadge, { status: 'rejected', advance: avance({ status: 'rejected' }) })
    );
    expect(html).toContain('Annulée');
    expect(html).not.toContain('Rejetée');
  });

  it('les annulées quittent la liste ; « Afficher les annulées » les remontre (retour d’Elsa du 03/12)', () => {
    const liste = [avance({ id: 'a' }), avance({ id: 'b', status: 'rejected' })];
    const ids = (statut: 'all' | 'rejected', afficherAnnulees = false) =>
      filtrerAvances(liste, { statut, nature: 'all', mois: '', afficherAnnulees }).map((a) => a.id);
    expect(ids('all')).toEqual(['a']);
    expect(ids('rejected')).toEqual([]);
    expect(ids('all', true)).toEqual(['a', 'b']);
    expect(ids('rejected', true)).toEqual(['b']);
  });

  it('le mois de versement est celui du versement, pas celui de la demande', () => {
    const versee = avance({ id: 'a', requested_date: '2026-09-30', date_de_versement: '2026-10-02' });
    const demandee = avance({ id: 'b', date_de_versement: null, payment_date: undefined, requested_date: '2026-11-05' });
    expect(moisDeVersement(versee)).toBe('2026-10');
    expect(moisDeVersement(demandee)).toBe('2026-11');
    expect(
      filtrerAvances([versee, demandee], { statut: 'all', nature: 'all', mois: '2026-10' }).map((a) => a.id)
    ).toEqual(['a']);
  });
});

describe('boutons « Modifier » et « Annuler l’avance »', () => {
  it('possibles tant qu’aucun bulletin validé n’a retenu l’avance', () => {
    expect(etatModifier(AVANCE)).toEqual({ possible: true, raison: null });
    expect(etatAnnuler(AVANCE)).toEqual({ possible: true, raison: null });
    const html = rendu(
      createElement(ActionsCorrectionAvance, { advance: AVANCE, onModifier: () => {}, onAnnuler: () => {} })
    );
    expect(html).toContain('>Modifier</button>');
    expect(html).toContain(">Annuler l'avance</button>");
    expect(html).not.toContain('disabled=""');
  });

  it('grisés avec la raison du serveur quand un bulletin validé l’a retenue', () => {
    const figee = avance({ motif_non_modifiable: FIGEE, motif_non_annulable: FIGEE });
    expect(etatModifier(figee)).toEqual({ possible: false, raison: FIGEE });
    const html = rendu(
      createElement(ActionsCorrectionAvance, { advance: figee, onModifier: () => {}, onAnnuler: () => {} })
    );
    expect(html.match(/disabled=""/g)).toHaveLength(2);
    expect(html.match(new RegExp(`title="${FIGEE.slice(0, 40)}`, 'g'))).toHaveLength(2);
    expect(indiceVerrou(figee)).toBe('Retenue sur un bulletin validé');
  });

  it('une avance annulée ne se modifie ni ne s’annule de nouveau', () => {
    const annulee = avance({
      status: 'rejected',
      motif_non_modifiable: undefined,
      motif_non_annulable: undefined,
    });
    expect(etatModifier(annulee).raison).toBe('Avance annulée : elle ne se modifie plus.');
    expect(etatAnnuler(annulee).raison).toBe('Avance déjà annulée.');
    expect(indiceVerrou(annulee)).toBeNull();
  });

  it('une annulation interrompue (versement restant) se reprend : le bouton reste ouvert', () => {
    const interrompue = avance({
      status: 'rejected',
      motif_non_modifiable: 'Avance annulée : elle ne se modifie plus.',
      motif_non_annulable: null,
      nb_versements: 1,
    });
    expect(etatAnnuler(interrompue)).toEqual({ possible: true, raison: null });
    const lignes = descriptionAnnulation(interrompue);
    expect(lignes[0]).toContain("est déjà annulée, mais son annulation n'est pas allée au bout");
    expect(lignes).toContain("Son versement enregistré est supprimé : l'export des acomptes ne le montrera plus.");
    expect(lignes).not.toContain('Elle quitte la liste et reste visible avec « Afficher les annulées ».');
  });
});

describe('Modifier', () => {
  it('le montant et la date sont préremplis, le montant se tape à la virgule', () => {
    const html = rendu(
      createElement(FormulaireModifierAvance, {
        advance: AVANCE,
        montant: 1027.44,
        onMontant: () => {},
        date: '2026-10-14',
        onDate: () => {},
        erreur: null,
      })
    );
    expect(html).toMatch(/id="avance-montant-edit"[^>]*inputMode="decimal"|inputMode="decimal"[^>]*id="avance-montant-edit"/);
    expect(html).toMatch(/id="avance-montant-edit"[^>]*value="1027,44"|value="1027,44"[^>]*id="avance-montant-edit"/);
    expect(html).toMatch(/id="avance-date-edit"[^>]*value="2026-10-14"/);
    expect(html).toContain('Le versement enregistré suit');
    expect(html).not.toContain('régénérez');
  });

  it('une retenue de brouillon : l’écran dit de régénérer le bulletin', () => {
    const html = rendu(
      createElement(FormulaireModifierAvance, {
        advance: avance({ retenues_brouillon: [{ year: 2026, month: 10, montant: 1027.44 }] }),
        montant: 300,
        onMontant: () => {},
        date: '2026-10-14',
        onDate: () => {},
        erreur: null,
      })
    );
    expect(html).toContain(
      "Le bulletin d'octobre 2026 (brouillon) retient déjà cette avance : après la modification, il ne se validera plus avant d'être régénéré."
    );
  });

  it('versée en plusieurs fois : la date ne se change pas ici, l’écran dit où', () => {
    const html = rendu(
      createElement(FormulaireModifierAvance, {
        advance: avance({ nb_versements: 2 }),
        montant: 1027.44,
        onMontant: () => {},
        date: '2026-10-14',
        onDate: () => {},
        erreur: "Refus du serveur affiché tel quel.",
      })
    );
    expect(html).toMatch(/id="avance-date-edit"[^>]*disabled=""/);
    expect(html).toContain('Versée en plusieurs fois');
    expect(html).toContain('Refus du serveur affiché tel quel.');
  });

  it('seuls les champs changés partent ; rien de changé, rien n’est envoyé', () => {
    expect(changementsAvance(AVANCE, 300, '2026-10-14')).toEqual({ requested_amount: 300 });
    expect(changementsAvance(AVANCE, 1027.44, '2026-11-05')).toEqual({ date_de_versement: '2026-11-05' });
    expect(changementsAvance(AVANCE, 1027.44, '2026-10-14')).toBeNull();
  });

  it('un montant vide, nul ou à trois décimales est refusé avec une phrase', () => {
    expect(refusMontant(null)).toBe('Saisissez un montant supérieur à 0.');
    expect(refusMontant(0)).toBe('Saisissez un montant supérieur à 0.');
    expect(refusMontant(12.345)).toBe('Deux chiffres après la virgule au plus.');
    expect(refusMontant(300)).toBeNull();
    expect(refusMontant(1027.44)).toBeNull();
  });
});

describe('Annuler l’avance', () => {
  it('la confirmation dit ce qui part et où retrouver l’avance', () => {
    const lignes = descriptionAnnulation(
      avance({ retenues_brouillon: [{ year: 2026, month: 10, montant: 1027.44 }] })
    );
    expect(lignes[0]).toMatch(/^L'avance de 1\s027,44\s€ de Prénom Fictif ne sera plus retenue sur aucun bulletin\.$/);
    expect(lignes).toContain("Son versement enregistré est supprimé : l'export des acomptes ne le montrera plus.");
    expect(lignes).toContain(
      "Le bulletin d'octobre 2026 (brouillon) retient déjà cette avance : après l'annulation, il ne se validera plus avant d'être régénéré."
    );
    expect(lignes[lignes.length - 1]).toBe('Elle quitte la liste et reste visible avec « Afficher les annulées ».');
  });

  it('avance de reprise sans versement : rien sur les versements', () => {
    const lignes = descriptionAnnulation(avance({ nb_versements: 0, approved_amount: undefined, requested_amount: 90.9 }));
    expect(lignes.join(' ')).not.toContain('versement');
    expect(lignes[0]).toMatch(/90,90\s€/);
  });

  it('le motif se saisit ; un refus du serveur reste affiché', () => {
    const html = rendu(
      createElement(ContenuAnnulerAvance, {
        advance: AVANCE,
        motif: '',
        onMotif: () => {},
        erreur: FIGEE,
      })
    );
    expect(html).toContain('id="avance-motif-annulation"');
    expect(html).toContain("déjà remboursée chez l’ancien logiciel");
    expect(html).toContain(FIGEE);
  });

  it('plusieurs brouillons : la phrase les nomme tous', () => {
    expect(
      phraseBrouillons(
        [
          { year: 2026, month: 11, montant: 10 },
          { year: 2026, month: 10, montant: 10 },
        ],
        "l'annulation"
      )
    ).toBe(
      "Les bulletins d'octobre 2026 et de novembre 2026 (brouillons) retiennent déjà cette avance : après l'annulation, ils ne se valideront plus avant d'être régénérés."
    );
  });

  it('le refus du serveur est montré tel quel', () => {
    expect(messageDErreur({ response: { data: { detail: FIGEE } } }, 'repli')).toBe(FIGEE);
    expect(messageDErreur(new Error('réseau'), 'repli')).toBe('repli');
  });
});

describe('l’argent d’un mois passé (retours d’Elsa du 03/12)', () => {
  it('la date du jour est la date locale, pas celle de Greenwich', () => {
    // 1 h 30 à Paris le 1er novembre : la veille en UTC.
    expect(dateLocaleDuJour(new Date(2026, 10, 1, 1, 30))).toBe('2026-11-01');
  });

  it('le versement est proposé à la date de l’avance, sinon au jour', () => {
    const maintenant = new Date(2026, 11, 3, 10, 0);
    expect(dateProposeeDuVersement(avance({ requested_date: '2026-10-14', date_de_versement: null, payment_date: undefined }), maintenant)).toBe('2026-10-14');
    expect(dateProposeeDuVersement(avance({ date_de_versement: '2026-10-20' }), maintenant)).toBe('2026-10-20');
    expect(dateProposeeDuVersement(avance({ requested_date: '', date_de_versement: null, payment_date: undefined }), maintenant)).toBe('2026-12-03');
  });

  it('une avance datée de demain se propose versée au plus tard aujourd’hui (date locale)', () => {
    const maintenant = new Date(2026, 11, 3, 23, 30);
    expect(dateProposeeDuVersement(avance({ requested_date: '2026-12-20', date_de_versement: null, payment_date: undefined }), maintenant)).toBe('2026-12-03');
    expect(dateProposeeDuVersement(avance({ date_de_versement: '2026-12-04' }), maintenant)).toBe('2026-12-03');
    expect(dateProposeeDuVersement(avance({ date_de_versement: '2026-12-03' }), maintenant)).toBe('2026-12-03');
  });

  it('« Déjà versé » se coche d’office pour un mois passé', () => {
    const maintenant = new Date(2026, 11, 3, 10, 0);
    expect(estDUnMoisPasse('2026-10-14', maintenant)).toBe(true);
    expect(estDUnMoisPasse('2026-12-01', maintenant)).toBe(false);
    expect(estDUnMoisPasse('', maintenant)).toBe(false);
  });

  it('le mois se lit dans le texte de la date, sans fuseau', () => {
    expect(anneeEtMois('2026-10-01')).toEqual({ year: 2026, month: 10 });
    expect(phraseBulletinDuVersement('2026-10-14')).toBe(
      'Retenu sur le bulletin d’octobre 2026 (ou le suivant, si celui-ci est déjà validé).'.replace('’', "'")
    );
  });
});

describe('le brouillon recalculé tout seul (S1b)', () => {
  it('dit les recalculés, puis ceux à régénérer', () => {
    expect(phraseApresLeGeste({ bulletins_recalcules: 'Bulletin d’octobre recalculé.', a_regenerer: null })).toBe(
      'Bulletin d’octobre recalculé.'
    );
    expect(phraseApresLeGeste({ bulletins_recalcules: null, a_regenerer: 'Régénérez octobre.' })).toBe('Régénérez octobre.');
    expect(phraseApresLeGeste({ bulletins_recalcules: 'A.', a_regenerer: 'B.' })).toBe('A. B.');
    expect(phraseApresLeGeste({})).toBeNull();
    expect(phraseApresLeGeste(null)).toBeNull();
  });
});
