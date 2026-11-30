import { describe, expect, it } from 'vitest';
import {
  RH_DSN_IMPORT_URL,
  avecOuSansImportDsn,
  peutImporterDesDsn,
  phrasesDeLaReprise,
  remarquesDeLaReprise,
  repriseAPoser,
} from './importRh';

describe('import des DSN par le RH', () => {
  it('le RH et l’administrateur importent, pas le collaborateur ni la consultation', () => {
    expect(peutImporterDesDsn({ role: 'rh' })).toBe(true);
    expect(peutImporterDesDsn({ role: 'admin' })).toBe(true);
    expect(peutImporterDesDsn({ role: 'collaborateur_rh' })).toBe(false);
    expect(peutImporterDesDsn({ role: 'collaborateur' })).toBe(false);
    expect(peutImporterDesDsn({ role: null })).toBe(false);
    expect(peutImporterDesDsn({ role: 'rh', consultation: true })).toBe(false);
    expect(peutImporterDesDsn({ role: 'collaborateur', platformAdmin: true })).toBe(true);
  });

  it('l’entrée de menu disparaît pour qui ne peut pas importer', () => {
    const groupes = [
      { items: [{ url: '/payroll' }, { url: RH_DSN_IMPORT_URL }] },
      { items: [{ url: '/exports' }] },
    ];
    expect(avecOuSansImportDsn(groupes, true)).toBe(groupes);
    expect(avecOuSansImportDsn(groupes, false).flatMap((g) => g.items.map((i) => i.url))).toEqual([
      '/payroll',
      '/exports',
    ]);
  });
});

describe('reprise des cumuls du cabinet', () => {
  it('une phrase par société, les manques mis en avant, sans doublon', () => {
    const phrases = phrasesDeLaReprise([
      { etat: 'a_poser', message: 'À la validation, Martine reprend les cumuls…' },
      { etat: 'partielle', message: 'Il manque les DSN de février 2026…' },
      { etat: 'partielle', message: 'Il manque les DSN de février 2026…' },
      { etat: 'posee', message: '' },
    ]);
    expect(phrases).toEqual([
      { message: 'À la validation, Martine reprend les cumuls…', aCorriger: false },
      { message: 'Il manque les DSN de février 2026…', aCorriger: true },
    ]);
    expect(phrasesDeLaReprise(undefined)).toEqual([]);
  });

  it('les remarques à vérifier se comptent par salarié', () => {
    const remarques = remarquesDeLaReprise([
      { etat: 'posee', message: 'x', a_verifier: { a: ['Congés incomplets'], b: ['Congés incomplets'] } },
    ]);
    expect(remarques).toEqual([{ message: 'Congés incomplets', salaries: 2 }]);
  });
});

describe('case « Reprendre la paie »', () => {
  it('proposée seulement quand une société peut reprendre', () => {
    expect(repriseAPoser([{ etat: 'a_poser', message: 'x' }])).toBe(true);
    expect(repriseAPoser([{ etat: 'bascule_existante', message: 'x' }])).toBe(false);
    expect(repriseAPoser([{ etat: 'partielle', message: 'x' }])).toBe(false);
    expect(repriseAPoser(undefined)).toBe(false);
  });
});
