import { describe, expect, it } from 'vitest';
import {
  compteurUneHeurePourUne,
  etatInterrupteurCompteur,
  phraseCompteurCoupe,
  reglageCompteur, dateDeDepartPeriode, moisDeDepartPeriode, moisDeFinDePeriode } from './compteurRecuperation';

describe('etatInterrupteurCompteur', () => {
  it('heures sup payées, compteur coupé : allumable', () => {
    const e = etatInterrupteurCompteur({
      hour_account_enabled: false,
      recovery_absence_enabled: true,
      hs_routing_policy: 'pay_all',
    });
    expect(e).toMatchObject({ allume: false, modifiable: true });
    expect(e.explication).toContain('restent payées');
  });

  it('heures sup payées, compteur tenu : coupable, et dit ce que la coupure masque', () => {
    const e = etatInterrupteurCompteur({
      hour_account_enabled: true,
      recovery_absence_enabled: true,
      hs_routing_policy: 'pay_all',
    });
    expect(e).toMatchObject({ allume: true, modifiable: true });
    expect(e.explication).toContain('soldes saisis restent enregistrés');
  });

  it('heures sup payées, un salarié toujours au compteur : le compteur ne se coupe pas', () => {
    const e = etatInterrupteurCompteur({
      hour_account_enabled: true,
      recovery_absence_enabled: true,
      hs_routing_policy: 'pay_all',
      salaries_toujours_au_compteur: 1,
    });
    expect(e).toMatchObject({ allume: true, modifiable: false });
    expect(e.explication).toContain('1 salarié a ses heures sup « toujours au compteur »');
  });

  it('compteur ouvert sans les repos pris : compté comme éteint, pour tout rallumer', () => {
    const e = etatInterrupteurCompteur({
      hour_account_enabled: true,
      recovery_absence_enabled: false,
      hs_routing_policy: 'pay_all',
    });
    expect(e.allume).toBe(false);
  });

  it('heures sup au compteur : toujours tenu, non modifiable', () => {
    for (const policy of ['account_all', 'franchise', 'manual'] as const) {
      const e = etatInterrupteurCompteur({
        hour_account_enabled: true,
        recovery_absence_enabled: true,
        hs_routing_policy: policy,
      });
      expect(e).toMatchObject({ allume: true, modifiable: false });
      expect(e.explication).toContain('Payées au bulletin');
    }
  });
});

describe('reglageCompteur', () => {
  it('allumé depuis « Payées », pose la règle « payées » (le défaut en base est la franchise)', () => {
    expect(reglageCompteur(true, { hour_account_enabled: false, hs_routing_policy: 'franchise' })).toEqual({
      hour_account_enabled: true,
      recovery_absence_enabled: true,
      hs_routing_policy: 'pay_all',
    });
    expect(reglageCompteur(true, { hour_account_enabled: true, hs_routing_policy: 'pay_all' })).toEqual({
      hour_account_enabled: true,
      recovery_absence_enabled: true,
      hs_routing_policy: 'pay_all',
    });
  });
  it('ne touche jamais une règle « au compteur » déjà choisie, ni à l’extinction', () => {
    expect(reglageCompteur(true, { hour_account_enabled: true, hs_routing_policy: 'franchise' })).not.toHaveProperty(
      'hs_routing_policy',
    );
    expect(reglageCompteur(false, { hour_account_enabled: true, hs_routing_policy: 'pay_all' })).not.toHaveProperty(
      'hs_routing_policy',
    );
  });
});

describe('phraseCompteurCoupe', () => {
  it('dit où allumer le compteur quand il est coupé', () => {
    const p = phraseCompteurCoupe({
      hour_account_enabled: false,
      recovery_absence_enabled: true,
      hs_routing_policy: 'pay_all',
    });
    expect(p).toContain('Tenir un compteur de récupération');
    expect(p).toContain('Heures supplémentaires');
  });

  it('rien quand le compteur est tenu, ni avant la lecture du réglage', () => {
    expect(
      phraseCompteurCoupe({
        hour_account_enabled: true,
        recovery_absence_enabled: true,
        hs_routing_policy: 'pay_all',
      }),
    ).toBeNull();
    expect(phraseCompteurCoupe(undefined)).toBeNull();
  });
});

describe('compteurUneHeurePourUne', () => {
  const REPORTE = {
    hour_account_enabled: true,
    hs_routing_policy: 'account_all',
    account_credit_source: 'surplus_over_modulated',
    max_account_balance_hours: 14,
  } as const;

  it('le compteur de modulation reporté vaut une heure pour une', () => {
    expect(compteurUneHeurePourUne(REPORTE)).toBe(true);
  });

  it('les autres compteurs portent la majoration', () => {
    expect(compteurUneHeurePourUne({ ...REPORTE, account_credit_source: 'overtime_only' })).toBe(false);
    expect(compteurUneHeurePourUne({ ...REPORTE, hs_routing_policy: 'franchise' })).toBe(false);
    expect(compteurUneHeurePourUne({ ...REPORTE, max_account_balance_hours: null })).toBe(false);
    expect(compteurUneHeurePourUne({ ...REPORTE, hour_account_enabled: false })).toBe(false);
    expect(compteurUneHeurePourUne(undefined)).toBe(false);
  });
});

describe('période de modulation (M1, 26/12)', () => {
  it('lit le mois de départ, janvier sans date', () => {
    expect(moisDeDepartPeriode(null)).toBe(1);
    expect(moisDeDepartPeriode('2026-09-01')).toBe(9);
  });
  it('enregistre la dernière occurrence du mois choisi', () => {
    const le26decembre = new Date(2026, 11, 26);
    expect(dateDeDepartPeriode(1, le26decembre)).toBe('2026-01-01');
    expect(dateDeDepartPeriode(12, le26decembre)).toBe('2026-12-01');
    expect(dateDeDepartPeriode(3, new Date(2026, 1, 10))).toBe('2025-03-01');
    // Même mois déjà enregistré : la date reste (enregistrer la carte en janvier
    // ne fait pas partir la période d'un an plus tard).
    expect(dateDeDepartPeriode(1, new Date(2027, 0, 5), '2026-01-01')).toBe('2026-01-01');
    expect(dateDeDepartPeriode(4, new Date(2027, 0, 5), '2026-01-01')).toBe('2026-04-01');
  });
  it('dit les mois de fin de période', () => {
    expect(moisDeFinDePeriode(12, 1)).toEqual([12]);
    expect(moisDeFinDePeriode(3, 1)).toEqual([3, 6, 9, 12]);
    expect(moisDeFinDePeriode(6, 9)).toEqual([2, 8]);
    expect(moisDeFinDePeriode(1, 1)).toHaveLength(12);
  });
});
