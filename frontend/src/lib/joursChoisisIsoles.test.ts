import { readFileSync } from 'node:fs';
import path from 'node:path';
import { describe, expect, it, vi } from 'vitest';

// Fuseau de Paris, fixé avant toute date : en UTC, le changement d'heure
// n'existe pas et le test du changement d'heure ne prouverait rien.
vi.hoisted(() => {
  process.env.TZ = 'Europe/Paris';
});

import { ECART_MAX_SANS_AVERTIR, avertissementJoursIsoles, ecartsEntreJoursChoisis } from './joursChoisisIsoles';

/**
 * 02/12 : un congé sans solde posé en croyant poser « du 01/10 au 09/11 » n'a
 * pris que ces deux jours. Le sélecteur d'un congé coche des jours : la
 * fenêtre dit, sous le sélecteur, que la période entre eux n'est pas prise.
 */
const j = (mois: number, jour: number, annee = 2026) => new Date(annee, mois - 1, jour);

describe('jours choisis loin les uns des autres', () => {
  it('le cas du 02/12 : 01/10 et 09/11', () => {
    expect(avertissementJoursIsoles([j(10, 1), j(11, 9)])).toBe(
      'Vous avez choisi 2 jours séparés (01/10 et 09/11), pas la période entre les deux. Pour une période, cochez chaque jour.',
    );
  });

  it('l’ordre des clics ne change rien, un jour coché deux fois compte une fois', () => {
    expect(avertissementJoursIsoles([j(11, 9), j(10, 1), new Date(2026, 9, 1, 14, 30)])).toBe(
      avertissementJoursIsoles([j(10, 1), j(11, 9)]),
    );
  });

  it('jours qui se suivent, une semaine de congés avec son week-end, un seul jour : rien', () => {
    expect(avertissementJoursIsoles([j(10, 5), j(10, 6), j(10, 7), j(10, 8), j(10, 9)])).toBeNull();
    expect(avertissementJoursIsoles([j(10, 2), j(10, 5), j(10, 6)])).toBeNull();
    expect(avertissementJoursIsoles([j(10, 1)])).toBeNull();
    expect(avertissementJoursIsoles([])).toBeNull();
    expect(avertissementJoursIsoles(undefined)).toBeNull();
  });

  it(`le seuil : plus de ${ECART_MAX_SANS_AVERTIR} jours non cochés entre deux jours cochés`, () => {
    // Lundi 05/10 et lundi 12/10 : 6 jours non cochés entre eux.
    expect(avertissementJoursIsoles([j(10, 5), j(10, 12)])).toBeNull();
    // 01/10 et 09/10 : 7 jours non cochés, encore rien.
    expect(avertissementJoursIsoles([j(10, 1), j(10, 9)])).toBeNull();
    // 01/10 et 10/10 : 8 jours non cochés, l'avertissement.
    expect(ecartsEntreJoursChoisis([j(10, 1), j(10, 10)])).toEqual([
      { avant: j(10, 1), apres: j(10, 10), joursNonCoches: 8 },
    ]);
    expect(avertissementJoursIsoles([j(10, 1), j(10, 10)])).toContain('2 jours séparés (01/10 et 10/10)');
  });

  describe('le changement d’heure ne fausse pas le compte (fuseau de Paris)', () => {
    const HEURE = 3_600_000;
    const JOUR = 24 * HEURE;
    /** Calculs naïfs sur l'écart en millisecondes, que le test doit faire tomber. */
    const naifParDefaut = (a: Date, b: Date) => Math.floor((b.getTime() - a.getTime()) / JOUR) - 1;
    const naifParExces = (a: Date, b: Date) => Math.ceil((b.getTime() - a.getTime()) / JOUR) - 1;

    it('le fuseau de Paris est bien appliqué (sinon ce bloc ne prouverait rien)', () => {
      expect(j(3, 28).getTimezoneOffset()).toBe(-60);
      expect(j(3, 30).getTimezoneOffset()).toBe(-120);
      expect(j(10, 24).getTimezoneOffset()).toBe(-120);
      expect(j(10, 26).getTimezoneOffset()).toBe(-60);
    });

    it('printemps (29/03/2026, journée de 23 h) : 21/03 et 30/03 sont séparés par 8 jours non cochés', () => {
      const [a, b] = [j(3, 21), j(3, 30)];
      expect(b.getTime() - a.getTime()).toBe(9 * JOUR - HEURE);
      // Le calcul naïf par défaut ne voit que 7 jours, et n'avertirait pas.
      expect(naifParDefaut(a, b)).toBe(7);
      expect(ecartsEntreJoursChoisis([a, b])[0]?.joursNonCoches).toBe(8);
      expect(avertissementJoursIsoles([a, b])).toBe(
        'Vous avez choisi 2 jours séparés (21/03 et 30/03), pas la période entre les deux. Pour une période, cochez chaque jour.',
      );
    });

    it('automne (25/10/2026, journée de 25 h) : 22/10 et 30/10 sont séparés par 7 jours non cochés', () => {
      const [a, b] = [j(10, 22), j(10, 30)];
      expect(b.getTime() - a.getTime()).toBe(8 * JOUR + HEURE);
      // Le calcul naïf par excès voit 8 jours, et avertirait à tort.
      expect(naifParExces(a, b)).toBe(8);
      expect(ecartsEntreJoursChoisis([a, b])).toEqual([]);
      expect(avertissementJoursIsoles([a, b])).toBeNull();
    });
  });

  it('plus de deux jours : la période qui manque est nommée', () => {
    expect(avertissementJoursIsoles([j(10, 1), j(10, 2), j(11, 9)])).toBe(
      'Vous avez choisi 3 jours, pas la période entre le 02/10 et le 09/11. Pour une période, cochez chaque jour.',
    );
    expect(avertissementJoursIsoles([j(10, 1), j(11, 9), j(11, 10), j(12, 1)])).toBe(
      'Vous avez choisi 4 jours, pas les périodes entre le 01/10 et le 09/11, et entre le 10/11 et le 01/12. ' +
        'Pour une période, cochez chaque jour.',
    );
    expect(avertissementJoursIsoles([j(1, 5), j(2, 5), j(3, 5), j(4, 5), j(5, 5)])).toBe(
      'Vous avez choisi 5 jours, pas les périodes entre le 05/01 et le 05/02, entre le 05/02 et le 05/03, et 2 autres. ' +
        'Pour une période, cochez chaque jour.',
    );
  });

  it('à cheval sur deux années : l’année est écrite', () => {
    expect(avertissementJoursIsoles([j(12, 15, 2026), j(1, 20, 2027)])).toBe(
      'Vous avez choisi 2 jours séparés (15/12/2026 et 20/01/2027), pas la période entre les deux. Pour une période, cochez chaque jour.',
    );
  });
});

describe('la fenêtre de congé affiche l’avertissement sans bloquer', () => {
  const modal = readFileSync(path.resolve(__dirname, '../components/AbsenceRequestModal.tsx'), 'utf8').replace(
    /\s+/g,
    ' ',
  );

  it('sous le sélecteur jour par jour, pas sous la période d’un arrêt', () => {
    expect(modal).toContain('const avertissementJoursEloignes = avertissementJoursIsoles(selectedDays);');
    expect(modal).toContain('{!isSaisiePeriode && avertissementJoursEloignes && (');
    expect(modal).toContain('data-testid="avertissement-jours-isoles"');
    // Juste après le sélecteur de jours.
    const selecteur = modal.indexOf('mode="multiple"');
    const avertissement = modal.indexOf('data-testid="avertissement-jours-isoles"');
    expect(selecteur).toBeGreaterThan(0);
    expect(avertissement).toBeGreaterThan(selecteur);
    expect(modal.slice(selecteur, avertissement)).toContain('</Popover>');
  });

  it('l’envoi ne dépend pas de l’avertissement', () => {
    // Logique d'envoi : de doSubmit jusqu'au rendu de la fenêtre.
    const debut = modal.indexOf('const doSubmit = async () => {');
    const logique = modal.slice(debut, modal.indexOf(' return ( <Dialog open={isOpen}', debut));
    expect(logique.length).toBeGreaterThan(1000);
    expect(logique).not.toContain('avertissementJoursEloignes');
    expect(modal).toContain('<Button onClick={handleSave} disabled={isLoading || cpBalanceExceeded}>');
    // Déclaré, testé, affiché : nulle part ailleurs.
    expect(modal.match(/avertissementJoursEloignes/g)).toHaveLength(3);
  });

  it('l’écran vouvoie : l’avertissement aussi', () => {
    expect(modal).toContain('Cliquez pour choisir les dates');
    expect(avertissementJoursIsoles([j(10, 1), j(11, 9)])).toMatch(/^Vous avez/);
    expect(avertissementJoursIsoles([j(10, 1), j(11, 9)])).not.toMatch(/\b(tu|ton|ta|tes|coche)\b/i);
  });
});
