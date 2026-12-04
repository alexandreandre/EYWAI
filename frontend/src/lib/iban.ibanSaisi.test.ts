import { describe, expect, it } from 'vitest';

import { titreDesAlertesPaie } from '@/features/employee-detail/utils/alertesPaie';
import { messageIbanAVerifier, problemeIbanSaisi, texteConfirmationIban } from '@/lib/iban';
import { buildRhPendingTasks } from '@/lib/rhPendingTasks';

// IBAN de démonstration de la norme (clé juste), puis le même avec un chiffre changé.
const BON = 'FR76 3000 6000 0112 3456 7890 189';
const CLE_FAUSSE = 'FR76 3000 6000 0112 3456 7890 188';

describe('IBAN à vérifier (04/12/2026 : « FR avec n’importe quel numéro, ça passait »)', () => {
  it('dit la raison d’un IBAN faux, rien pour un IBAN juste, vide, ou payé sans virement', () => {
    expect(problemeIbanSaisi(CLE_FAUSSE)).toContain('Clé de contrôle');
    expect(problemeIbanSaisi('FR76 1234 5678 9012 3456')).toContain('longueur incorrecte');
    expect(problemeIbanSaisi(BON)).toBeNull();
    expect(problemeIbanSaisi('')).toBeNull();
    expect(problemeIbanSaisi(CLE_FAUSSE, 'cheque')).toBeNull();
  });

  it('la confirmation dit que la fiche s’enregistre mais que le virement reste bloqué', () => {
    expect(texteConfirmationIban('Clé fausse.')).toMatch(/s'enregistrer quand même.*virement des salaires restera bloqué/);
  });

  it('le tableau de bord porte la tâche « IBAN à vérifier », vers la liste filtrée', () => {
    const vide = {
      pendingAbsences: 0, pendingExpenses: 0, obsoleteRates: 0, expiringContracts: 0, endOfTrialPeriods: 0,
      residenceExpire: 0, residenceRenew: 0, residenceMissing: 0, medicalEnabled: false, medicalOverdue: 0,
      medicalDue30: 0, ribTotal: 0, annualReviewsUpcoming: 0, recruitmentEnabled: false, recruitmentPending: 0,
      schedulesDue: 0, workMedalsAwaiting: 0, rttClosable: 0, modulationAlerts: 0, cetPending: 0,
      incompleteProfiles: 0, pendingSignatures: 0,
    };
    expect(buildRhPendingTasks(vide).find((t) => t.id === 'iban')).toBeUndefined();
    const tache = buildRhPendingTasks({ ...vide, ibanAVerifier: 2 }).find((t) => t.id === 'iban');
    expect(tache).toMatchObject({ label: 'IBAN à vérifier', count: 2, href: '/employees?alert=iban' });
  });

  it('le filtre de la liste et le bandeau de la fiche le disent en clair', () => {
    expect(messageIbanAVerifier(1)).toMatch(/^1 salarié a un IBAN faux sur sa fiche/);
    expect(messageIbanAVerifier(3)).toMatch(/^3 salariés ont un IBAN faux sur leur fiche/);
    expect(titreDesAlertesPaie(['iban_a_verifier'])).toBe('IBAN à vérifier');
    expect(titreDesAlertesPaie(['prevoyance_formule_non_attribuee'])).toBe('Prévoyance à compléter');
    expect(titreDesAlertesPaie(['prevoyance_cadre_absente', 'iban_a_verifier'])).toBe('À vérifier sur la fiche');
  });
});
