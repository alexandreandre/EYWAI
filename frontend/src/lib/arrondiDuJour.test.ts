import { describe, expect, it } from 'vitest';

import type { ActualHoursData } from '@/api/calendar';

import { affichageArrondi, enRetard, retardProposable } from './arrondiDuJour';
import { horairesAEnvoyer } from './horairesDuJour';

const NOTE = { debut: '06:00', fin: '14:30', pause: 30, releve: 7.9, heures: 8, retard: 12 };
const JOUR = { jour: 1, type: 'travail', heures_faites: 8, debut: '06:12', fin: '14:36', arrondi: NOTE };

describe('affichageArrondi', () => {
  it('un jour sans note s’affiche comme avant', () => {
    expect(affichageArrondi({ ...JOUR, arrondi: null })).toBeNull();
    expect(affichageArrondi({ heures_faites: 8 })).toBeNull();
    expect(affichageArrondi(undefined)).toBeNull();
  });

  it('montre le pointé, dessous l’arrondi, et le retard', () => {
    const vu = affichageArrondi(JOUR)!;
    expect(vu.pointe).toBe('06:12 – 14:36');
    expect(vu.arrondi).toBe('06:00 – 14:30');
    expect(vu.retard).toBe('Retard 12 min');
    expect(vu.garde).toBeNull();
    expect(vu.detail).toBe(
      'Pointé 06:12 – 14:36. Compté 06:00 – 14:30, moins 30 min de pause. Total du relevé : 7,9 h. En retard de 12 min.'
    );
  });

  it('dit qu’une arrivée en avance compte en heures sup', () => {
    const note = { debut: '06:30', debut_compte: '05:30', avance: 60, fin: '12:00', pause: 0, releve: 6.5, heures: 6.5 };
    const vu = affichageArrondi({ jour: 30, type: 'travail', heures_faites: 6.5, debut: '05:30', fin: '12:00', arrondi: note })!;
    expect(vu.arrondi).toBe('05:30 – 12:00');
    expect(vu.detail).toContain('Arrivée 60 min avant le poste de 06:30 : comptée en heures sup.');
  });

  it('dit pourquoi un jour n’est pas arrondi', () => {
    const vu = affichageArrondi({
      ...JOUR,
      heures_faites: 7.9,
      fin: null,
      arrondi: { motif: 'depart_manquant', releve: 7.9, heures: 7.9, retard: 0 },
    })!;
    expect(vu.pointe).toBe('06:12 – ?');
    expect(vu.arrondi).toBeNull();
    expect(vu.garde).toBe('Non arrondi : départ manquant');
    expect(vu.retard).toBeNull();
  });

  it('dit qu’un badge a été oublié', () => {
    expect(affichageArrondi({ ...JOUR, arrondi: { ...NOTE, badge_oublie: true } })!.detail).toContain(
      'Un badge a été oublié : la sortie est le dernier badge.'
    );
  });

  it('dit que les heures ont été corrigées à la main', () => {
    expect(affichageArrondi({ ...JOUR, heures_faites: 7.75 })!.detail).toContain(
      'Heures corrigées à la main (l’import avait mis 8 h).'
    );
  });

  it('dit que la tolérance a ramené le jour au prévu', () => {
    expect(affichageArrondi({ ...JOUR, arrondi: { ...NOTE, tolerance: true } })!.detail).toContain(
      'écart dans la tolérance'
    );
  });

  it('un jour qui n’est plus travaillé ne montre rien', () => {
    expect(affichageArrondi({ ...JOUR, heures_faites: 0 })).toBeNull();
    expect(enRetard({ ...JOUR, heures_faites: 0 })).toBe(false);
  });
});

describe('le retard marqué à la main', () => {
  it('l’emporte sur la note, avant même l’enregistrement', () => {
    expect(enRetard({ ...JOUR, retard: false })).toBe(false);
    expect(affichageArrondi({ ...JOUR, retard: false })!.retard).toBeNull();
    expect(affichageArrondi({ heures_faites: 8, retard: true })!.retard).toBe('Retard');
  });

  it('ne se propose que sur un jour travaillé d’un mois arrondi', () => {
    const saisi: ActualHoursData = { jour: 2, type: 'travail', heures_faites: 8 };
    expect(retardProposable(saisi, [saisi])).toBe(false);
    expect(retardProposable(saisi, [saisi, JOUR])).toBe(true);
    expect(retardProposable({ ...saisi, heures_faites: 0 }, [JOUR])).toBe(false);
  });

  it('part au serveur, la note non', () => {
    expect(horairesAEnvoyer([{ ...JOUR, retard: false }])).toEqual([
      { jour: 1, type: 'travail', heures_faites: 8, debut: '06:12', retard: false },
    ]);
    expect(horairesAEnvoyer([JOUR])[0]).not.toHaveProperty('retard');
  });
});
