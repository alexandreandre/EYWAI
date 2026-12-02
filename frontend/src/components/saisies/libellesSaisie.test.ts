import { describe, expect, it } from 'vitest';

import {
  LIBELLE_SOUMISE_COTISATIONS,
  LIBELLE_SOUMISE_IMPOT,
  heuresDeclareesDeLaSaisie,
  messageAucuneSaisie,
  messageBulletinsARecalculer,
  moisEnToutesLettres,
  pastilleSoumise,
  phraseSaisiePonctuelle,
  sousTitreSaisies,
} from './libellesSaisie';

describe('phraseSaisiePonctuelle', () => {
  it('nomme le mois du bulletin, pas « le mois en cours »', () => {
    const phrase = phraseSaisiePonctuelle(2026, 8);
    expect(phrase).toContain('août 2026');
    expect(phrase).not.toContain('mois en cours');
  });

  it('sans mois connu, reste vraie', () => {
    expect(phraseSaisiePonctuelle(undefined, undefined)).not.toContain('mois en cours');
  });
});

describe('moisEnToutesLettres', () => {
  it('écrit le mois en français, en minuscules', () => {
    expect(moisEnToutesLettres(2026, 10)).toBe('octobre 2026');
    expect(moisEnToutesLettres(2026, 2)).toBe('février 2026');
  });
});

describe('vocabulaire commun des saisies', () => {
  it('une seule formulation pour la page, le tableau et la fenêtre', () => {
    expect(LIBELLE_SOUMISE_COTISATIONS).toBe('Soumise à cotisations');
    expect(LIBELLE_SOUMISE_IMPOT).toBe("Soumise à l'impôt");
  });

  it('la pastille du bulletin reprend les mots du tableau', () => {
    expect(pastilleSoumise(true)).toBe('Soumise à cotisations');
    expect(pastilleSoumise(false)).toBe('Non soumise à cotisations');
  });

  it('le sous-titre nomme le mois affiché, jamais « en cours »', () => {
    expect(sousTitreSaisies(2026, 7, false)).toContain('juillet 2026');
    expect(sousTitreSaisies(2026, 7, false)).not.toContain('en cours');
    expect(sousTitreSaisies(2026, 7, true)).toContain('juillet 2026');
    expect(sousTitreSaisies(2026, 7, true)).toContain('ce salarié');
  });
});

describe('messageBulletinsARecalculer', () => {
  const nom = (id: string) => ({ a: 'Camille Test', b: 'Dominique Essai', c: 'Claude Exemple', d: 'Alix Modèle' })[id] ?? 'Inconnu';
  const cible = (employee_id: string, month = 10) => ({ employee_id, year: 2026, month });

  it('un seul bulletin : le nom du salarié et le mois', () => {
    expect(messageBulletinsARecalculer([cible('a')], nom)).toBe(
      "Le bulletin d'octobre 2026 de Camille Test est à recalculer.",
    );
  });

  it("élision devant une voyelle, pas devant une consonne", () => {
    expect(messageBulletinsARecalculer([cible('a', 8)], nom)).toContain("d'août 2026");
    expect(messageBulletinsARecalculer([cible('a', 9)], nom)).toContain('de septembre 2026');
  });

  it('plusieurs bulletins : accordé au pluriel, noms écrits', () => {
    expect(messageBulletinsARecalculer([cible('a'), cible('b')], nom)).toBe(
      "Les bulletins d'octobre 2026 de Camille Test et Dominique Essai sont à recalculer.",
    );
  });

  it('beaucoup de bulletins : le nombre, sans liste interminable', () => {
    const texte = messageBulletinsARecalculer([cible('a'), cible('b'), cible('c'), cible('d')], nom);
    expect(texte).toBe("4 bulletins d'octobre 2026 sont à recalculer.");
  });

  it('aucun bulletin : rien à dire', () => {
    expect(messageBulletinsARecalculer([], nom)).toBeNull();
  });

  it('recherche impossible : le dit au lieu de se taire', () => {
    expect(messageBulletinsARecalculer(null, nom)).toContain('à recalculer');
  });
});

describe('messageBulletinsARecalculer : élision devant le nom', () => {
  const nom = (id: string) => ({ a: 'Élodie Test', b: 'Camille Test', c: 'Hélène Essai' })[id] ?? 'Inconnu';
  const cible = (employee_id: string) => ({ employee_id, year: 2026, month: 10 });

  it("« d'Élodie Test » et non « de Élodie Test »", () => {
    expect(messageBulletinsARecalculer([cible('a')], nom)).toBe(
      "Le bulletin d'octobre 2026 d'Élodie Test est à recalculer.",
    );
  });
  it('dans la liste, seul le premier nom suit « de »', () => {
    expect(messageBulletinsARecalculer([cible('a'), cible('b')], nom)).toBe(
      "Les bulletins d'octobre 2026 d'Élodie Test et Camille Test sont à recalculer.",
    );
  });
});

describe('heuresDeclareesDeLaSaisie : les heures sup corrigées depuis le bulletin', () => {
  it('le palier à 25 % se lit en heures', () => {
    expect(
      heuresDeclareesDeLaSaisie({
        name: 'Heures supplémentaires (corrigées au bulletin)',
        payroll_quantity: 6,
      }),
    ).toEqual({ libelle: 'Heures sup. corrigées au bulletin : 6 h à 25 %', quantite: '6 h' });
  });
  it('le palier à 50 % aussi, avec la virgule française', () => {
    expect(
      heuresDeclareesDeLaSaisie({
        name: 'Heures supplémentaires majorées à 50 % (corrigées au bulletin)',
        payroll_quantity: 2.5,
      }),
    ).toEqual({ libelle: 'Heures sup. corrigées au bulletin : 2,5 h à 50 %', quantite: '2,5 h' });
  });
  it('une saisie ordinaire n’est pas touchée', () => {
    expect(heuresDeclareesDeLaSaisie({ name: 'Prime de chantier', payroll_quantity: null })).toBeNull();
  });
});

describe('messageAucuneSaisie', () => {
  const regle = (label: string, sort_order: number, autre: Partial<{ enabled: boolean; generation_mode: string }> = {}) => ({
    label,
    sort_order,
    enabled: true,
    generation_mode: 'auto',
    ...autre,
  });
  const modePaie = { auBulletin: true, boutonPreparer: false };

  it('sans règle automatique, la phrase d\'avant', () => {
    expect(messageAucuneSaisie(2026, 10, [], modePaie)).toBe('Aucune saisie enregistrée pour ce mois.');
    expect(
      messageAucuneSaisie(
        2026,
        10,
        [regle('Panier', 0, { enabled: false }), regle('Astreinte', 1, { generation_mode: 'suggest' })],
        modePaie,
      ),
    ).toBe('Aucune saisie enregistrée pour ce mois.');
  });

  it('en mode paie : les primes viennent avec le bulletin du mois', () => {
    expect(
      messageAucuneSaisie(2026, 10, [regle("Prime d'assiduité", 2), regle('Panier', 1), regle('Panier de nuit', 3)], modePaie),
    ).toBe(
      'Aucune saisie enregistrée pour octobre 2026. '
        + "Les primes automatiques (Panier, Prime d'assiduité et Panier de nuit) s'écrivent quand vous lancez le bulletin du mois. "
        + "Lancez la paie d'octobre pour les voir ici.",
    );
  });

  it('au-delà de trois règles, les trois premières et des points de suspension', () => {
    const message = messageAucuneSaisie(
      2026,
      3,
      [regle('Panier', 0), regle('Pause payée', 1), regle('Heures de nuit', 2), regle('Prime de nuit', 3)],
      modePaie,
    );
    expect(message).toContain('(Panier, Pause payée, Heures de nuit…)');
    expect(message).toContain('Lancez la paie de mars pour les voir ici.');
  });

  it('une seule règle : au singulier', () => {
    expect(messageAucuneSaisie(2026, 8, [regle('Panier', 0), regle('Panier', 1)], modePaie)).toBe(
      'Aucune saisie enregistrée pour août 2026. '
        + "La prime automatique « Panier » s'écrit quand vous lancez le bulletin du mois. "
        + "Lancez la paie d'août pour la voir ici.",
    );
  });

  it('hors mode paie, le bouton « Préparer variables du mois » est cité', () => {
    expect(
      messageAucuneSaisie(2026, 10, [regle('Panier', 0), regle('Pause payée', 1)], { auBulletin: true, boutonPreparer: true }),
    ).toContain("s'écrivent quand vous lancez le bulletin du mois, ou avec « Préparer variables du mois ».");
  });

  it('réglage « avant le bulletin » coupé, en mode paie : rien ne les écrit, la phrase d\'avant', () => {
    expect(
      messageAucuneSaisie(2026, 10, [regle('Panier', 0)], { auBulletin: false, boutonPreparer: false }),
    ).toBe('Aucune saisie enregistrée pour ce mois.');
  });

  it('réglage coupé, hors mode paie : seulement le bouton, pas « Lancez la paie »', () => {
    const message = messageAucuneSaisie(2026, 10, [regle('Panier', 0), regle('Pause payée', 1)], {
      auBulletin: false,
      boutonPreparer: true,
    });
    expect(message).toBe(
      'Aucune saisie enregistrée pour octobre 2026. '
        + "Les primes automatiques (Panier et Pause payée) s'écrivent avec « Préparer variables du mois ».",
    );
  });
});
