import { describe, expect, it } from 'vitest';
import {
  afficherSelecteurDeSociete,
  confirmationSuppressionValide,
  erreurNomSocieteDeTest,
  libelleFichierDsn,
  nomSocieteDeTest,
  peutCreerSocieteDeTest,
  peutSupprimerSocieteDeTest,
  societeApresSuppression,
  societesDeTestCreeesPar,
  type AccesSociete,
} from './societesDeTest';

const MOI = 'compte-1';
const AUTRE = 'compte-2';

function acces(id: string, role: string, autres: Partial<AccesSociete> = {}): AccesSociete {
  return { company_id: id, company_name: `Société ${id}`, role, ...autres };
}

function deTest(id: string, createur: string | null, autres: Partial<AccesSociete> = {}) {
  return acces(id, 'rh', {
    company_name: `Test — ${id}`,
    societe_de_test: true,
    societe_de_test_creee_par: createur,
    ...autres,
  });
}

describe('nom de la société de test', () => {
  it('fait précéder le nom de « Test — », sans doublon ni espaces en trop', () => {
    expect(nomSocieteDeTest('Plasturgie')).toBe('Test — Plasturgie');
    expect(nomSocieteDeTest('  Cabinet   essai ')).toBe('Test — Cabinet essai');
    expect(nomSocieteDeTest('Test — Plasturgie')).toBe('Test — Plasturgie');
    expect(nomSocieteDeTest('test - Plasturgie')).toBe('Test — Plasturgie');
    expect(nomSocieteDeTest('TEST: Métallurgie')).toBe('Test — Métallurgie');
  });

  it('refuse un nom trop court ou trop long, comme le serveur', () => {
    expect(erreurNomSocieteDeTest('A')).toMatch(/au moins 2 caractères/);
    expect(erreurNomSocieteDeTest('Test — ')).toMatch(/au moins 2 caractères/);
    expect(erreurNomSocieteDeTest('x'.repeat(81))).toMatch(/ne dépasse pas 80/);
    expect(erreurNomSocieteDeTest('x'.repeat(80))).toBeNull();
    expect(erreurNomSocieteDeTest('Plasturgie')).toBeNull();
  });
});

describe('qui peut créer une société de test', () => {
  it('un RH ou un admin d’au moins une société', () => {
    expect(peutCreerSocieteDeTest([acces('a', 'rh')], false)).toBe(true);
    expect(peutCreerSocieteDeTest([acces('a', 'collaborateur'), acces('b', 'admin')], false)).toBe(
      true,
    );
  });

  it('ni un collaborateur, ni un collaborateur RH, ni un compte en consultation', () => {
    expect(peutCreerSocieteDeTest([acces('a', 'collaborateur')], false)).toBe(false);
    expect(peutCreerSocieteDeTest([acces('a', 'collaborateur_rh')], false)).toBe(false);
    expect(peutCreerSocieteDeTest([acces('a', 'rh', { lecture_seule: true })], false)).toBe(false);
    expect(peutCreerSocieteDeTest([], false)).toBe(false);
  });

  it('un admin de la plateforme', () => {
    expect(peutCreerSocieteDeTest([], true)).toBe(true);
  });
});

describe('qui peut supprimer une société de test', () => {
  it('son créateur, un admin de la société ou de la plateforme', () => {
    expect(peutSupprimerSocieteDeTest(deTest('t', MOI), MOI, false)).toBe(true);
    expect(peutSupprimerSocieteDeTest(deTest('t', AUTRE, { role: 'admin' }), MOI, false)).toBe(
      true,
    );
    expect(peutSupprimerSocieteDeTest(deTest('t', AUTRE), MOI, true)).toBe(true);
  });

  it('pas un autre RH, pas une vraie société, pas en consultation', () => {
    expect(peutSupprimerSocieteDeTest(deTest('t', AUTRE), MOI, false)).toBe(false);
    expect(peutSupprimerSocieteDeTest(deTest('t', null), MOI, false)).toBe(false);
    expect(peutSupprimerSocieteDeTest(acces('a', 'admin'), MOI, true)).toBe(false);
    expect(peutSupprimerSocieteDeTest(deTest('t', MOI, { lecture_seule: true }), MOI, false)).toBe(
      false,
    );
    expect(peutSupprimerSocieteDeTest(null, MOI, true)).toBe(false);
  });
});

describe('confirmation de la suppression', () => {
  it('le nom exact, aux espaces près', () => {
    expect(confirmationSuppressionValide(' Test —  Essai ', 'Test — Essai')).toBe(true);
    expect(confirmationSuppressionValide('test — essai', 'Test — Essai')).toBe(false);
    expect(confirmationSuppressionValide('Essai', 'Test — Essai')).toBe(false);
    expect(confirmationSuppressionValide('', '')).toBe(false);
  });
});

describe('sélecteur de société', () => {
  it('s’affiche avec plusieurs sociétés, ou une seule quand on peut créer', () => {
    expect(afficherSelecteurDeSociete([acces('a', 'rh'), acces('b', 'rh')], false)).toBe(true);
    expect(afficherSelecteurDeSociete([acces('a', 'rh')], true)).toBe(true);
    expect(afficherSelecteurDeSociete([acces('a', 'collaborateur')], false)).toBe(false);
    expect(afficherSelecteurDeSociete([], true)).toBe(false);
  });
});

describe('après la suppression', () => {
  it('passe dans la société principale, sinon une vraie société, sinon une autre', () => {
    const liste = [
      deTest('t1', MOI),
      acces('a', 'rh'),
      acces('b', 'rh', { is_primary: true }),
      deTest('t2', MOI),
    ];
    expect(societeApresSuppression(liste, 't1')).toBe('b');
    expect(societeApresSuppression([deTest('t1', MOI), acces('a', 'rh'), deTest('t2', MOI)], 't1'))
      .toBe('a');
    expect(societeApresSuppression([deTest('t1', MOI), deTest('t2', MOI)], 't1')).toBe('t2');
    expect(societeApresSuppression([deTest('t1', MOI)], 't1')).toBeNull();
  });

  it('compte les sociétés de test créées par ce compte', () => {
    const liste = [deTest('t1', MOI), deTest('t2', AUTRE), deTest('t3', null), acces('a', 'rh')];
    expect(societesDeTestCreeesPar(liste, MOI)).toBe(1);
    expect(societesDeTestCreeesPar(liste, null)).toBe(0);
  });
});

describe('nature du fichier DSN à l’écran', () => {
  it('une société de test ne montre que des fichiers d’essai', () => {
    expect(libelleFichierDsn(false, true)).toBe("fichier d'essai (société de test)");
    expect(libelleFichierDsn(true, true)).toBe("fichier d'essai (société de test)");
    expect(libelleFichierDsn(true, false)).toBe("fichier d'essai");
    expect(libelleFichierDsn(false, false)).toBe('fichier réel');
  });
});
