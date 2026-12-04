import { describe, expect, it } from 'vitest';

import {
  classificationDuNiveauMetallurgie,
  classificationManquante,
  classificationPourEnvoi,
  libelleClassification,
  valeurDuChoix,
} from './classificationConventionnelle';
import {
  buildDefaultValues,
  buildUpdatePayload,
  optionsDeClassification,
} from '@/features/employee-detail/components/employeeProfileFormUtils';

/** La liste de la convention (art. 62.1) : 18 classes, deux par groupe, sans coefficient. */
const LISTE_3248 = Array.from({ length: 18 }, (_, i) => ({
  groupe_emploi: 'ABCDEFGHI'[Math.floor(i / 2)],
  classe_emploi: i + 1,
}));

function fiche(classification: Record<string, unknown>) {
  return {
    id: 'e-metal',
    first_name: 'Essai',
    last_name: 'Metallurgie',
    collective_agreement_id: 'cc-metallurgie',
    classification_conventionnelle: classification,
  } as unknown as Parameters<typeof buildDefaultValues>[0];
}

describe('la classe de la métallurgie lue dans le niveau de la DSN (03/12/2026)', () => {
  it.each([
    ['8 D', 'D', 8],
    ['Groupe,D,Classe,8,', 'D', 8],
    ['groupe , d , classe , 8', 'D', 8],
    ['D8', 'D', 8],
    ['11 F', 'F', 11],
    ['7', 'D', 7],
  ])('« %s » donne le groupe %s, classe %i', (niveau, groupe, classe) => {
    expect(classificationDuNiveauMetallurgie({ idcc: '3248', niveau_dsn: niveau })).toEqual({
      groupe_emploi: groupe,
      classe_emploi: classe,
    });
  });

  it.each(['Groupe,,Classe,,', 'Apprenti', '710', '19 I', ''])('« %s » ne donne rien', (niveau) => {
    expect(classificationDuNiveauMetallurgie({ idcc: '3248', niveau_dsn: niveau })).toBeNull();
  });

  it('hors métallurgie, rien (la plasturgie garde son coefficient)', () => {
    expect(classificationDuNiveauMetallurgie({ idcc: '0292', niveau_dsn: '7' })).toBeNull();
  });
});

describe('la fiche montre la classe de la métallurgie', () => {
  it.each(['Groupe,D,Classe,8,', '8 D'])('niveau « %s » : la liste part de « Groupe D - Classe 8 »', (niveau) => {
    const f = fiche({ idcc: '3248', niveau_dsn: niveau, pcs: '628a' });
    const depart = buildDefaultValues(f).classification_conventionnelle;
    expect(depart).toEqual({ groupe_emploi: 'D', classe_emploi: 8, coefficient: undefined });
    const options = optionsDeClassification(LISTE_3248, f);
    expect(options).toEqual(LISTE_3248);
    const choisie = options.find((c) => valeurDuChoix(c) === valeurDuChoix(depart));
    expect(choisie && libelleClassification(choisie)).toBe('Groupe D - Classe 8');
  });

  it('sous l’ancienne liste (coefficients), la classe de la fiche s’ajoute aux choix', () => {
    const ancienne = [{ groupe_emploi: 'D', classe_emploi: 2, coefficient: 300 }];
    expect(optionsDeClassification(ancienne, fiche({ idcc: '3248', niveau_dsn: 'Groupe,D,Classe,8,' }))).toEqual([
      ...ancienne,
      { groupe_emploi: 'D', classe_emploi: 8 },
    ]);
  });

  it('un simple enregistrement n’écrit rien dans la classification', () => {
    const classification = { idcc: '3248', niveau_dsn: 'Groupe,D,Classe,8,', pcs: '628a' };
    const f = fiche(classification);
    expect(buildUpdatePayload(buildDefaultValues(f), f).classification_conventionnelle).toEqual(classification);
  });

  it('une autre classe choisie s’écrit (ce qui change seulement), sans coefficient inventé', () => {
    const classification = { idcc: '3248', niveau_dsn: '8 D' };
    const f = fiche(classification);
    const valeurs = buildDefaultValues(f);
    valeurs.classification_conventionnelle = { groupe_emploi: 'D', classe_emploi: 7, coefficient: undefined };
    expect(buildUpdatePayload(valeurs, f).classification_conventionnelle).toEqual({ ...classification, classe_emploi: 7 });
    valeurs.classification_conventionnelle = { groupe_emploi: 'E', classe_emploi: 9, coefficient: undefined };
    expect(buildUpdatePayload(valeurs, f).classification_conventionnelle).toEqual({
      ...classification,
      groupe_emploi: 'E',
      classe_emploi: 9,
    });
  });
});

describe('créer un salarié de la métallurgie', () => {
  it('une classe sans coefficient suffit', () => {
    expect(classificationManquante('cc-metallurgie', { groupe_emploi: 'D', classe_emploi: 8 })).toBe(false);
    expect(classificationPourEnvoi({ groupe_emploi: 'D', classe_emploi: 8 })).toEqual({
      groupe_emploi: 'D',
      classe_emploi: 8,
    });
  });

  it('sans classe ni coefficient, la classification reste demandée', () => {
    expect(classificationManquante('cc-metallurgie', { groupe_emploi: 'D' })).toBe(true);
    expect(classificationManquante('cc-metallurgie', { groupe_emploi: '', classe_emploi: 0 })).toBe(true);
  });
});
