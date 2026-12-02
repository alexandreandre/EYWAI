import { describe, expect, it } from 'vitest';
import type { DsnImportAnnulationApercu } from '@/api/dsnImport';
import {
  confirmationValide,
  lotAnnule,
  phraseDeLAnnulationEnSuspens,
  phraseDuLotAnnule,
  phrasesDeLApercu,
  proposerLAnnulation,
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
  ...champs,
});

describe('« Annuler ce dépôt »', () => {
  it('le bouton : un dépôt validé, ou une société vierge remplie puis échouée ; jamais un lot annulé', () => {
    expect(proposerLAnnulation({ status: 'committed', summary: {} })).toBe(true);
    expect(proposerLAnnulation({ status: 'previewed', summary: {} })).toBe(false);
    expect(proposerLAnnulation({ status: 'committing', summary: {} })).toBe(false);
    expect(proposerLAnnulation({ status: 'failed', summary: {} })).toBe(false);
    expect(
      proposerLAnnulation({ status: 'failed', summary: { commit_report: { societe_remplie: { company_id: 'c' } } } }),
    ).toBe(true);
    const annule = { status: 'failed', summary: { annulation: { etat: 'faite', le: '2026-12-02T20:00:00Z' } } };
    expect(lotAnnule(annule)).toBe(true);
    expect(proposerLAnnulation(annule)).toBe(false);
    // Une annulation interrompue se relance depuis le même bouton.
    expect(proposerLAnnulation({ status: 'committed', summary: { annulation: { etat: 'interrompue' } } })).toBe(true);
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
    const un = phrasesDeLApercu(apercu({ salaries: 1, comptes: 1, bascule: null, acces_gardes: 0, avec_photo: false }));
    expect(un[0]).toContain('1 salarié retiré, avec ses absences');
    expect(un.some((p) => p.includes('reprise de la paie'))).toBe(false);
    expect(un.some((p) => p.includes("avant que Martine garde l'état d'avant"))).toBe(true);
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
