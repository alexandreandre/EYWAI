import { describe, expect, it } from 'vitest';
import { messageEnregistrementImpossible } from './bilanEnregistrement';
import {
  joursEcritsDuLot,
  phraseAlertesMasquees,
  phraseArrondis,
  phraseEcartsOcr,
  phraseEnregistrement,
  phraseEnregistrementPartiel,
  phraseHorsReleve,
  phraseJoursEnConflit,
  phraseJoursPreserves,
} from './bilanEnregistrement';

describe('joursEcritsDuLot', () => {
  it('prend le nombre de jours écrits du résumé du lot', () => {
    expect(joursEcritsDuLot({ committed_days: 3 }, [{ days: [{ nature: 'reel' }, { nature: 'prevu' }] }])).toBe(3);
  });

  it('sans résumé, ne compte que les jours réels (pas le prévu)', () => {
    expect(
      joursEcritsDuLot(undefined, [
        { days: [{ nature: 'reel' }, { nature: 'prevu' }, { nature: 'reel' }, { nature: 'prevu' }] },
      ]),
    ).toBe(2);
  });
});

describe('phraseArrondis', () => {
  const jour = (j: number) => ({ employee_id: 'e1', annee: 2026, mois: 10, jour: j });

  it('se tait quand la société n’arrondit pas', () => {
    expect(phraseArrondis(undefined)).toBe('');
    expect(phraseArrondis({ jours: 0, retards: [], gardes: [] })).toBe('');
  });

  it('dit les jours arrondis, les retards et les jours laissés au relevé', () => {
    expect(
      phraseArrondis({
        jours: 37,
        retards: [{ ...jour(1), retard: 12 }, { ...jour(2), retard: 5 }],
        gardes: [{ ...jour(3), motif: 'depart_manquant' }],
      }),
    ).toBe(
      ' Arrivées et départs arrondis : 37 jours, dont 2 retards. 1 jour garde les heures du relevé, sans arrondi (la raison est au calendrier).',
    );
    expect(phraseArrondis({ jours: 1, retards: [], gardes: [] })).toBe(
      ' Arrivées et départs arrondis : 1 jour, aucun retard.',
    );
    expect(phraseArrondis({ jours: 3, badges_oublies: 2, retards: [], gardes: [] })).toBe(
      ' Arrivées et départs arrondis : 3 jours, aucun retard. Badge oublié sur 2 jours : compté jusqu’au dernier badge.',
    );
  });
});

describe('phraseEnregistrement', () => {
  it('accorde salarié et jour, sans « (s) »', () => {
    expect(phraseEnregistrement(1, 3)).toBe('1 salarié · 3 jours mis à jour.');
    expect(phraseEnregistrement(2, 1)).toBe('2 salariés · 1 jour mis à jour.');
    expect(phraseEnregistrement(1, 0)).toBe('1 salarié · 0 jour mis à jour.');
  });
});

describe('phrases accordées de la revue', () => {
  it('jours portant des heures sur un arrêt ou une absence', () => {
    expect(phraseJoursEnConflit(3)).toBe(
      '3 jours portent des heures alors que le planning les marque en arrêt ou en absence : le bulletin sera refusé tant que ce n’est pas corrigé (voir détail).',
    );
    expect(phraseJoursEnConflit(1)).toBe(
      '1 jour porte des heures alors que le planning le marque en arrêt ou en absence : le bulletin sera refusé tant que ce n’est pas corrigé (voir détail).',
    );
  });

  it('jours laissés en l’état', () => {
    expect(phraseJoursPreserves(2)).toBe('2 jours laissés en l’état : absence validée (voir détail).');
    expect(phraseJoursPreserves(1)).toBe('1 jour laissé en l’état : absence validée (voir détail).');
  });

  it('enregistrement partiel', () => {
    expect(phraseEnregistrementPartiel(12, 2)).toBe('12 jours · 2 échecs.');
    expect(phraseEnregistrementPartiel(1, 1)).toBe('1 jour · 1 échec.');
  });

  it('écarts vision/OCR et alertes masquées', () => {
    expect(phraseEcartsOcr(2)).toBe('2 écarts vision/OCR — vérifiez les heures signalées.');
    expect(phraseEcartsOcr(1)).toBe('1 écart vision/OCR — vérifiez les heures signalées.');
    expect(phraseAlertesMasquees(3)).toBe('3 alertes masquées (salariés hors PDF)');
    expect(phraseAlertesMasquees(1)).toBe('1 alerte masquée (salarié hors PDF)');
    expect(phraseHorsReleve(2)).toBe('2 salariés du roster absents du relevé — normal, non affichés.');
    expect(phraseHorsReleve(1)).toBe('1 salarié du roster absent du relevé — normal, non affiché.');
  });
});

describe('messageEnregistrementImpossible', () => {
  const refus = (status: number, detail: unknown) =>
    Object.assign(new Error(`Request failed with status code ${status}`), {
      response: { status, data: { detail } },
    });

  it('affiche la phrase du serveur, jamais « Request failed with status code »', () => {
    for (const [status, phrase] of [
      [409, 'Le relevé « S39.xlsx » est déjà enregistré : relancez l’import pour le relire.'],
      [403, 'Le relevé « S43.xlsx » a été importé par un autre utilisateur.'],
      [400, 'Salarié relu absent des relevés importés : Jeanne Exemple.'],
    ] as const) {
      expect(messageEnregistrementImpossible(refus(status, phrase))).toBe(phrase);
    }
  });

  it('une erreur locale garde son message ; sinon une phrase d’enregistrement', () => {
    expect(messageEnregistrementImpossible(new Error('Lot introuvable'))).toBe('Lot introuvable');
    expect(messageEnregistrementImpossible(null)).toBe("L'enregistrement a échoué.");
  });
});
