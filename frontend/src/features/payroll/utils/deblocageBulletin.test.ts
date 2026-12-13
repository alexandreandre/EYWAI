import { describe, expect, it } from 'vitest';

import { consequencesDuDeblocage, PHRASE_DONNEES_DU_JOUR, PHRASE_VERSION_GARDEE } from './deblocageBulletin';

describe('consequencesDuDeblocage', () => {
  it('remis : dit que le salarié ne le verra plus et que l’écart de net se règle', () => {
    const phrases = consequencesDuDeblocage({
      status: 'valide',
      remis_le: '2026-12-09',
      bulletin_remis: true,
      exports_du_mois: [],
    });
    expect(phrases).toHaveLength(4);
    expect(phrases[1]).toContain('reçu le 9 décembre 2026');
    expect(phrases[1]).toContain('jusqu’à la nouvelle validation');
    expect(phrases.slice(2)).toEqual([PHRASE_DONNEES_DU_JOUR, PHRASE_VERSION_GARDEE]);
  });

  it('pas encore remis : rien ne change pour le salarié', () => {
    const phrases = consequencesDuDeblocage({ status: 'valide', remis_le: '2027-01-01', bulletin_remis: false });
    expect(phrases[1]).toBe('Le salarié ne l’a pas encore reçu : il verra la version que vous validerez.');
  });

  it('nomme une fois chaque export déjà fait', () => {
    const phrases = consequencesDuDeblocage({
      status: 'valide',
      exports_du_mois: [
        { type: 'dsn', libelle: 'DSN', date: '2026-12-10', a_refaire: false },
        { type: 'dsn', libelle: 'DSN', date: '2026-12-11', a_refaire: false },
        { type: 'virements', libelle: 'Virements', date: '2026-12-10', a_refaire: false },
      ],
    });
    expect(phrases.at(-1)).toBe('Déjà exporté pour ce mois : DSN, Virements. À refaire après la correction.');
  });
});
