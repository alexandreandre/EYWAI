import { describe, expect, it } from 'vitest';

import {
  ajouterLesContratsDeLaFiche,
  ordresEnDouble,
  tauxOuMontant,
} from '@/features/company/utils/contratsComplementaires';

describe('contrats complémentaires', () => {
  it("garde l'ordre d'un contrat connu et numérote les nouveaux", () => {
    const { contrats, ajoutes } = ajouterLesContratsDeLaFiche(
      [{ reference: '3000845P', organisme: 'P0942', ordre: '2' }],
      [
        { reference: '0NF7224M', organisme: 'P0942', libelle: 'Santé' },
        { reference: '3000845P', organisme: 'P0942', libelle: 'Prévoyance' },
      ],
    );
    expect(ajoutes).toBe(1);
    expect(contrats).toEqual([
      { reference: '3000845P', organisme: 'P0942', ordre: '2', libelle: 'Prévoyance' },
      { reference: '0NF7224M', organisme: 'P0942', delegataire: '', nature: '01', ordre: '1', libelle: 'Santé' },
    ]);
  });

  it('signale deux fois le même ordre', () => {
    expect(ordresEnDouble([{ reference: 'A', organisme: 'X', ordre: '1' }, { reference: 'B', organisme: 'X', ordre: '1' }])).toEqual(['1']);
  });

  it('écrit un taux ou un montant', () => {
    expect(tauxOuMontant({ taux: '4.715', montant: '' })).toBe('4,715 %');
    expect(tauxOuMontant({ taux: '', montant: '62.32' })).toBe('62,32 €');
  });
});
