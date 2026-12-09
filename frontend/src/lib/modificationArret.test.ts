import { describe, expect, it } from 'vitest';
import {
  changementsArret,
  choixInitial,
  naturesProposees,
  subrogationAChoisir,
  typeApresNature,
  typesProposes,
} from './modificationArret';

const maladie = { type: 'arret_maladie', arret_type: 'maladie_simple', subrogation_active: false };

describe("modifier un arrêt déjà posé (retour d'Elsa du 09/12)", () => {
  it('rien ne change tant que rien n’est choisi', () => {
    expect(changementsArret(maladie, choixInitial(maladie))).toBeNull();
  });

  it('un arrêt maladie redevient un accident du travail', () => {
    const nature = 'arret_at';
    const arretType = typeApresNature(nature, 'maladie_simple', 'maladie_simple');
    expect(arretType).toBe('accident_travail');
    expect(changementsArret(maladie, { nature, arretType, subrogation: false })).toEqual({
      type: 'arret_at',
      arret_type: 'accident_travail',
    });
  });

  it('seule la subrogation change', () => {
    const at = { type: 'arret_at', arret_type: 'accident_travail', subrogation_active: true };
    expect(changementsArret(at, { ...choixInitial(at), subrogation: false })).toEqual({
      subrogation_active: false,
    });
  });

  it('le type gardé quand il va avec la nouvelle nature', () => {
    expect(typeApresNature('arret_maladie_pro', 'rechute_at', 'rechute_at')).toBe('rechute_at');
  });

  it('pas de bascule vers ou depuis le mi-temps thérapeutique', () => {
    expect(typesProposes('arret_maladie', 'maladie_simple').map((t) => t.value)).not.toContain(
      'mi_temps_therapeutique',
    );
    expect(typesProposes('arret_at', 'mi_temps_therapeutique').map((t) => t.value)).toEqual([
      'mi_temps_therapeutique',
    ]);
    expect(naturesProposees('mi_temps_therapeutique').map((n) => n.value)).toEqual([
      'arret_maladie',
      'arret_at',
      'arret_maladie_pro',
    ]);
  });

  it('le congé supplémentaire de naissance n’a pas de subrogation à choisir', () => {
    const csn = { type: 'arret_maternite', arret_type: 'conge_supplementaire_naissance', subrogation_active: false };
    expect(subrogationAChoisir('conge_supplementaire_naissance')).toBe(false);
    expect(changementsArret(csn, { ...choixInitial(csn), subrogation: true })).toBeNull();
  });

  it('un arrêt importé reçoit la subrogation affichée dès qu’on enregistre', () => {
    const importe = { ...maladie, subrogation_active: true, subrogation_saisie: false };
    expect(changementsArret(importe, choixInitial(importe))).toBeNull();
    expect(changementsArret(importe, { ...choixInitial(importe), arretType: 'ald' })).toEqual({
      arret_type: 'ald',
      subrogation_active: true,
    });
  });
});
