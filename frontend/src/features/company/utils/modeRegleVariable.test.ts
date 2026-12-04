import { describe, expect, it } from 'vitest';

import { champsDuMode, LIBELLES_MODE_REGLE, modeDeLaRegle } from './modeRegleVariable';

describe('RG-MODE : la fenêtre d’une règle dit le même mode que la liste', () => {
  it('une règle désactivée se lit « Désactivée », quel que soit son mode d’écriture', () => {
    expect(modeDeLaRegle({ enabled: false, generation_mode: 'auto' })).toBe('desactivee');
    expect(modeDeLaRegle({ enabled: false, generation_mode: 'suggest' })).toBe('desactivee');
    expect(LIBELLES_MODE_REGLE[modeDeLaRegle({ enabled: false, generation_mode: 'auto' })]).toMatch(/^Désactivée/);
  });

  it('une règle active se lit par son mode d’écriture ; automatique par défaut', () => {
    expect(modeDeLaRegle({ enabled: true, generation_mode: 'auto' })).toBe('auto');
    expect(modeDeLaRegle({ enabled: true, generation_mode: 'suggest' })).toBe('suggest');
    expect(modeDeLaRegle({})).toBe('auto');
  });

  it('le choix écrit les deux champs', () => {
    expect(champsDuMode('auto', 'suggest')).toEqual({ enabled: true, generation_mode: 'auto' });
    expect(champsDuMode('suggest', 'auto')).toEqual({ enabled: true, generation_mode: 'suggest' });
  });

  it('désactiver garde le mode d’écriture, pour réactiver comme avant', () => {
    expect(champsDuMode('desactivee', 'suggest')).toEqual({ enabled: false, generation_mode: 'suggest' });
    expect(champsDuMode('desactivee', undefined)).toEqual({ enabled: false, generation_mode: 'auto' });
  });
});
