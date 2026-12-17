import { describe, expect, it } from 'vitest';

import type { ParametrageDsn } from '@/api/dsnParametrage';
import { depuisLeServeur, phraseUrssaf, versLaRequete } from './dsnParametrage';

const SERVEUR: ParametrageDsn = {
  emetteur_siren: '123456789',
  emetteur_nic: '00015',
  emetteur_raison_sociale: 'ACME INDUSTRIE',
  emetteur_rue: '1 RUE DE LA PAIX',
  emetteur_code_postal: '75001',
  emetteur_ville: 'PARIS',
  contact_emetteur_nom: 'MARTIN',
  contact_emetteur_email: 'rh@acme.example',
  contact_emetteur_telephone: '0102030405',
  naf: '2561Z',
  idcc: '3248',
  contacts_declaration: [
    { nom: 'MARTIN', telephone: '0102030405', email: 'rh@acme.example', code_destinataire: '01' },
  ],
  manques: [],
  complet: true,
  urssaf_siret: '78861779300013',
  urssaf_source: 'reprise_dsn',
  urssaf_iban: 'FR7630006000011234567890189',
  urssaf_bic: 'AGRIFRPP',
  nombre_versements: 3,
  nombre_organismes_complementaires: 1,
  source: 'reprise_dsn',
  source_fichier: 'novembre.dsn',
  source_date: null,
};

describe('réglages DSN à l’écran', () => {
  it('le formulaire ne garde que les champs modifiables', () => {
    const form = depuisLeServeur(SERVEUR);
    expect(form).not.toHaveProperty('manques');
    expect(form).not.toHaveProperty('nombre_versements');
    expect(form.emetteur_siren).toBe('123456789');
  });

  it('un contact laissé vide ne part pas au serveur', () => {
    const form = depuisLeServeur(SERVEUR);
    form.contacts_declaration.push({ nom: ' ', telephone: '', email: '', code_destinataire: '01' });
    expect(versLaRequete(form).contacts_declaration).toHaveLength(1);
  });

  it('dit d’où vient l’Urssaf, ou quoi faire si elle manque', () => {
    expect(phraseUrssaf(SERVEUR)).toBe(
      'Urssaf destinataire : SIRET 78861779300013, repris de la DSN déposée.',
    );
    expect(phraseUrssaf({ urssaf_siret: '78861779300013', urssaf_source: 'fiche_societe' })).toContain(
      'pris sur la fiche société',
    );
    expect(phraseUrssaf({ urssaf_siret: '78861779300013', urssaf_source: 'saisie' })).toContain(
      'saisi dans Martine',
    );
    expect(phraseUrssaf({ urssaf_siret: null, urssaf_source: null })).toContain('saisissez ci-dessous');
  });

  it('l’Urssaf ne part au serveur que si elle a été modifiée', () => {
    const initial = depuisLeServeur(SERVEUR);
    const inchangee = versLaRequete(depuisLeServeur(SERVEUR), initial);
    expect(inchangee).not.toHaveProperty('urssaf_siret');
    expect(inchangee).not.toHaveProperty('urssaf_iban');

    const form = depuisLeServeur(SERVEUR);
    form.urssaf_bic = 'AGRIFRPPXXX';
    const modifiee = versLaRequete(form, initial);
    expect(modifiee.urssaf_siret).toBe('78861779300013');
    expect(modifiee.urssaf_bic).toBe('AGRIFRPPXXX');
  });
});
