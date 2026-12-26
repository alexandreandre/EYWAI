import { describe, expect, it } from 'vitest';

import { lienDeLAlerte } from './lienDeLAlerte';

describe('lien d’une alerte vers l’écran qui la corrige', () => {
  it('mutuelle, prévoyance, IBAN : la fiche, formulaire ouvert', () => {
    for (const code of ['mutuelle_absente_ou_dispense', 'prevoyance_cadre_absente', 'iban_a_verifier']) {
      expect(lienDeLAlerte(code, 'e1')).toEqual({
        href: '/employees/e1?modifier=fiche',
        libelle: 'Corriger sur la fiche',
      });
    }
  });

  it('l’effectif : les paramètres de paie de la société', () => {
    expect(lienDeLAlerte('effectif_annee_non_saisi', null)?.href).toBe('/company?tab=paie&section=taux-paie');
  });

  it('une alerte de calcul n’a pas de lien', () => {
    expect(lienDeLAlerte('net_superieur_brut', 'e1')).toBeNull();
    expect(lienDeLAlerte('mutuelle_absente_ou_dispense', null)).toBeNull();
    expect(lienDeLAlerte('', 'e1')).toBeNull();
  });
});
