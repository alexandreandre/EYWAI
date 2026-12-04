import { describe, expect, it } from 'vitest';
import {
  ajouterLesJours,
  bilanPoseGroupee,
  joursOuvresDeLaPeriode,
  phrasePeriodeAjoutee,
  selectionAvecPlage,
} from './poseDeConges';

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

describe('congé « du … au … » (04/12)', () => {
  it('le pont du jeudi 12 au vendredi 13 novembre 2026 : deux jours', () => {
    const p = joursOuvresDeLaPeriode('2026-11-12', '2026-11-13');
    expect(p?.jours.map(iso)).toEqual(['2026-11-12', '2026-11-13']);
  });

  it('une semaine et un week-end : les jours ouvrés seulement, les fériés à part', () => {
    // Du lundi 9 au dimanche 15 novembre 2026, mercredi 11 férié.
    const p = joursOuvresDeLaPeriode('2026-11-09', '2026-11-15', (d) => d.getDate() === 11 && d.getMonth() === 10);
    expect(p?.jours.map(iso)).toEqual(['2026-11-09', '2026-11-10', '2026-11-12', '2026-11-13']);
    expect(p?.weekEnds).toBe(2);
    expect(p?.feries).toBe(1);
    expect(phrasePeriodeAjoutee(p!)).toBe(
      '4 jours ajoutés (du lundi au vendredi). 2 jours de week-end et 1 jour férié non ajoutés.',
    );
  });

  it('dates à l’envers remises dans l’ordre ; un seul jour ; date illisible', () => {
    expect(joursOuvresDeLaPeriode('2026-11-13', '2026-11-12')?.jours.map(iso)).toEqual(['2026-11-12', '2026-11-13']);
    expect(joursOuvresDeLaPeriode('2026-11-12', '')?.jours.map(iso)).toEqual(['2026-11-12']);
    expect(joursOuvresDeLaPeriode('12/11/2026', '2026-11-13')).toBeNull();
    expect(joursOuvresDeLaPeriode('2026-01-01', '2027-06-01')).toBeNull();
  });

  it('un week-end seul : rien n’est ajouté, et c’est dit', () => {
    const p = joursOuvresDeLaPeriode('2026-11-14', '2026-11-15')!;
    expect(p.jours).toEqual([]);
    expect(phrasePeriodeAjoutee(p)).toBe('Aucun jour ouvré dans cette période : rien n’a été ajouté. 2 jours de week-end non ajoutés.');
  });

  it('les jours s’ajoutent à ceux déjà cochés, sans doublon', () => {
    const deja = [new Date(2026, 10, 12), new Date(2026, 10, 20)];
    const ajout = joursOuvresDeLaPeriode('2026-11-12', '2026-11-13')!.jours;
    expect(ajouterLesJours(deja, ajout).map(iso)).toEqual(['2026-11-12', '2026-11-13', '2026-11-20']);
  });
});

describe('Maj+clic dans le calendrier de la fiche', () => {
  it('un clic coche ou décoche le jour', () => {
    expect(selectionAvecPlage([3], null, 5, false)).toEqual([3, 5]);
    expect(selectionAvecPlage([3, 5], 3, 5, false)).toEqual([3]);
  });

  it('Maj+clic coche toute la période depuis le dernier jour cliqué, dans les deux sens', () => {
    expect(selectionAvecPlage([12], 12, 16, true)).toEqual([12, 13, 14, 15, 16]);
    expect(selectionAvecPlage([20], 20, 18, true)).toEqual([18, 19, 20]);
    // Sans jour cliqué avant : un clic simple.
    expect(selectionAvecPlage([], null, 7, true)).toEqual([7]);
  });
});

describe('pose groupée : le résultat salarié par salarié', () => {
  const noms: Record<string, string> = { a: 'Salarié A', b: 'Salarié B', c: 'Salarié C' };
  it('dit les créés, les refus et pourquoi, les avertissements', () => {
    const bilan = bilanPoseGroupee(
      [
        { employee_id: 'a', statut: 'cree' },
        { employee_id: 'b', statut: 'refuse', raison: 'Après le dernier jour travaillé.' },
        { employee_id: 'c', statut: 'cree', avertissement: 'Solde de RTT insuffisant' },
      ],
      (id) => noms[id] ?? 'salarié',
    );
    expect(bilan.titre).toBe('Congé posé pour 2 salariés ; 1 refus.');
    expect(bilan.crees).toEqual(['Salarié A', 'Salarié C']);
    expect(bilan.refuses).toEqual([{ nom: 'Salarié B', raison: 'Après le dernier jour travaillé.' }]);
    expect(bilan.avertissements).toEqual([{ nom: 'Salarié C', texte: 'Solde de RTT insuffisant' }]);
  });

  it('tout posé, ou rien', () => {
    expect(bilanPoseGroupee([{ employee_id: 'a', statut: 'cree' }], () => 'X').titre).toBe('Congé posé pour 1 salarié.');
    expect(bilanPoseGroupee([{ employee_id: 'a', statut: 'refuse' }], () => 'X')).toMatchObject({
      titre: 'Aucun congé posé : 1 refus.',
      refuses: [{ nom: 'X', raison: 'La demande n’a pas été enregistrée.' }],
    });
  });
});
