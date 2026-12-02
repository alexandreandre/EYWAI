import { describe, expect, it } from 'vitest';
import type { DsnImportAnnulationApercu } from '@/api/dsnImport';
import {
  confirmationValide,
  decompteDesLignes,
  lotAnnule,
  phraseDeLAnnulationEnSuspens,
  phraseDuLotAnnule,
  phrasesDeLApercu,
} from './importRh';

const apercu = (champs: Partial<DsnImportAnnulationApercu> = {}): DsnImportAnnulationApercu => ({
  batch_id: 'lot',
  possible: true,
  nom_actuel: 'Société fictive SARL',
  nom_avant: 'Société test vierge',
  salaries: 8,
  comptes: 8,
  acces_gardes: 2,
  bascule: '2026-03',
  avec_photo: true,
  lignes_a_retirer: { employees: 8, employee_schedules: 8 },
  equipes_gardees: 0,
  tables_laissees: [],
  ...champs,
});

describe('« Annuler ce dépôt »', () => {
  it('un lot annulé se reconnaît à sa marque, pas à son statut « échec »', () => {
    expect(lotAnnule({ summary: { annulation: { etat: 'faite', le: '2026-12-02T20:00:00Z' } } })).toBe(true);
    expect(lotAnnule({ summary: { annulation: { etat: 'interrompue' } } })).toBe(false);
    expect(lotAnnule({ summary: {} })).toBe(false);
  });

  it('le nom tapé : casse, espaces et apostrophe libres ; jamais un nom vide', () => {
    expect(confirmationValide('  société FICTIVE   sarl ', 'Société fictive SARL')).toBe(true);
    expect(confirmationValide("L’atelier", "L'atelier")).toBe(true);
    expect(confirmationValide('Société test vierge', 'Société fictive SARL')).toBe(false);
    expect(confirmationValide('', '')).toBe(false);
    expect(confirmationValide('x', null)).toBe(false);
  });

  it('ce qui sera retiré, dit avant de confirmer', () => {
    const phrases = phrasesDeLApercu(apercu());
    expect(phrases[0]).toContain('8 salariés retirés');
    expect(phrases[1]).toContain('8 comptes salariés supprimés');
    expect(phrases).toContain('La reprise de la paie posée à fin mars 2026 est retirée.');
    expect(phrases.some((p) => p.startsWith('« Société fictive SARL » redevient « Société test vierge »'))).toBe(true);
    expect(phrases.some((p) => p.includes('autres comptes (2'))).toBe(true);
    expect(phrases[1]).toContain('ceux des salariés de ce dépôt');
    const un = phrasesDeLApercu(apercu({ salaries: 1, comptes: 1, bascule: null, acces_gardes: 0, equipes_gardees: 1 }));
    expect(un[0]).toContain('1 salarié retiré, avec ses absences');
    expect(un.some((p) => p.includes('reprise de la paie'))).toBe(false);
    expect(un).toContain("1 équipe gardée : elle porte les droits d'autres comptes.");
  });

  it('le décompte par table, du plus gros au plus petit', () => {
    expect(decompteDesLignes({ employees: 2, employee_schedules: 9, teams: 0, absence_requests: 2 })).toEqual({
      total: 13,
      tables: [
        { table: 'employee_schedules', lignes: 9 },
        { table: 'absence_requests', lignes: 2 },
        { table: 'employees', lignes: 2 },
      ],
    });
    expect(decompteDesLignes(undefined)).toEqual({ total: 0, tables: [] });
  });

  it('dans l’historique, un lot annulé dit quand et combien de salariés', () => {
    const phrase = phraseDuLotAnnule({
      annulation: { etat: 'faite', le: '2026-12-02T20:00:00Z', bilan: { salaries_retires: 8 } },
    });
    expect(phrase).toMatch(/^Annulé le .+ : 8 salariés retirés$/);
    expect(phraseDuLotAnnule({ annulation: { etat: 'interrompue' } })).toBeNull();
    expect(phraseDuLotAnnule({})).toBeNull();
  });

  it('une annulation interrompue ou en cours se voit dans l’historique', () => {
    expect(
      phraseDeLAnnulationEnSuspens({ annulation: { etat: 'interrompue', message: 'Arrêtée à l’étape « comptes ».' } }),
    ).toBe('Arrêtée à l’étape « comptes ».');
    expect(phraseDeLAnnulationEnSuspens({ annulation: { etat: 'en_cours' } })).toBe('Annulation en cours…');
    expect(phraseDeLAnnulationEnSuspens({ annulation: { etat: 'faite' } })).toBeNull();
    expect(phraseDeLAnnulationEnSuspens({})).toBeNull();
  });
});
