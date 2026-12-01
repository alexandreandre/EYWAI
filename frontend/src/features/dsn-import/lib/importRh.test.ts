import { describe, expect, it } from 'vitest';
import {
  AVANT_LA_PREMIERE_PAIE,
  commitReportFromSummary,
  RH_DSN_IMPORT_URL,
  afficherBandeauDepotDsn,
  avecOuSansImportDsn,
  peutImporterDesDsn,
  phraseDeLaSocieteRemplie,
  phraseDesSalariesImportes,
  phrasesDeLaReprise,
  phrasesDuPartage,
  remarquesDeLaReprise,
  repriseAPoser,
} from './importRh';

describe('import des DSN par le RH', () => {
  it('le RH et l’administrateur importent, pas le collaborateur ni la consultation', () => {
    expect(peutImporterDesDsn({ role: 'rh' })).toBe(true);
    expect(peutImporterDesDsn({ role: 'admin' })).toBe(true);
    expect(peutImporterDesDsn({ role: 'collaborateur_rh' })).toBe(false);
    expect(peutImporterDesDsn({ role: 'collaborateur' })).toBe(false);
    expect(peutImporterDesDsn({ role: null })).toBe(false);
    expect(peutImporterDesDsn({ role: 'rh', consultation: true })).toBe(false);
    expect(peutImporterDesDsn({ role: 'collaborateur', platformAdmin: true })).toBe(true);
  });

  it('le bandeau rouge du dépôt : société sans salarié, compte qui peut importer', () => {
    expect(afficherBandeauDepotDsn({ peutImporter: true, effectifActif: 0 })).toBe(true);
    expect(afficherBandeauDepotDsn({ peutImporter: true, effectifActif: 12 })).toBe(false);
    expect(afficherBandeauDepotDsn({ peutImporter: false, effectifActif: 0 })).toBe(false);
    // Tableau de bord pas encore chargé : rien.
    expect(afficherBandeauDepotDsn({ peutImporter: true, effectifActif: undefined })).toBe(false);
    expect(afficherBandeauDepotDsn({ peutImporter: true, effectifActif: null })).toBe(false);
  });

  it('l’entrée de menu disparaît pour qui ne peut pas importer', () => {
    const groupes = [
      { items: [{ url: '/payroll' }, { url: RH_DSN_IMPORT_URL }] },
      { items: [{ url: '/exports' }] },
    ];
    expect(avecOuSansImportDsn(groupes, true)).toBe(groupes);
    expect(avecOuSansImportDsn(groupes, false).flatMap((g) => g.items.map((i) => i.url))).toEqual([
      '/payroll',
      '/exports',
    ]);
  });
});

describe('reprise des cumuls du cabinet', () => {
  it('une phrase par société, les manques mis en avant, sans doublon', () => {
    const phrases = phrasesDeLaReprise([
      { etat: 'a_poser', message: 'À la validation, Martine reprend les cumuls…' },
      { etat: 'partielle', message: 'Il manque les DSN de février 2026…' },
      { etat: 'partielle', message: 'Il manque les DSN de février 2026…' },
      { etat: 'posee', message: '' },
    ]);
    expect(phrases).toEqual([
      { message: 'À la validation, Martine reprend les cumuls…', ton: 'info' },
      { message: 'Il manque les DSN de février 2026…', ton: 'a_corriger' },
    ]);
    expect(phrasesDeLaReprise(undefined)).toEqual([]);
  });

  it('les remarques à vérifier se comptent par salarié', () => {
    const remarques = remarquesDeLaReprise([
      { etat: 'posee', message: 'x', a_verifier: { a: ['Congés incomplets'], b: ['Congés incomplets'] } },
    ]);
    expect(remarques).toEqual([{ message: 'Congés incomplets', salaries: 2 }]);
  });
});

describe('case « Reprendre la paie »', () => {
  it('proposée seulement quand une société peut reprendre', () => {
    expect(repriseAPoser([{ etat: 'a_poser', message: 'x' }])).toBe(true);
    expect(repriseAPoser([{ etat: 'bascule_existante', message: 'x' }])).toBe(false);
    expect(repriseAPoser([{ etat: 'partielle', message: 'x' }])).toBe(false);
    expect(repriseAPoser(undefined)).toBe(false);
  });
});

describe('après la validation', () => {
  it('seule une reprise posée a la coche ; une case non cochée informe ; un manque alerte', () => {
    const tons = phrasesDeLaReprise([
      { etat: 'posee', message: 'Cumuls repris' },
      { etat: 'non_demandee', message: 'Paie non reprise (case non cochée)' },
      { etat: 'bascule_existante', message: 'Déjà posée' },
      { etat: 'sans_societe', message: 'Établissement sans société' },
    ]).map((p) => p.ton);
    expect(tons).toEqual(['fait', 'info', 'info', 'a_corriger']);
  });
});

describe('partage d’une société créée', () => {
  const items = [
    { item_type: 'establishment', source_ref: 'etab:11122233700011', mapped_payload: { siret: '11122233700011', company_name: 'Client Fictif' } },
    { item_type: 'establishment', source_ref: 'etab:12345678200010', mapped_payload: { siret: '12345678200010', company_name: 'Déjà Suivie' } },
    { item_type: 'employee', source_ref: 'emp:x:1', mapped_payload: {} },
  ];
  const summary = {
    sirets_resolus: { '11122233700011': null, '12345678200010': 'societe-a' },
    partage_des_societes_creees: { comptes: ['Anne Fictive', 'Paul Exemple'] },
  };

  it('nomme les comptes qui verront chaque société créée, et elle seule', () => {
    expect(phrasesDuPartage(summary, items)).toEqual([
      'La nouvelle société Client Fictif sera visible par : Anne Fictive, Paul Exemple.',
    ]);
  });

  it('suit le nom corrigé à l’aperçu', () => {
    expect(
      phrasesDuPartage(summary, items, { 'etab:11122233700011': { company_name: 'Nom Corrigé' } }),
    ).toEqual(['La nouvelle société Nom Corrigé sera visible par : Anne Fictive, Paul Exemple.']);
  });

  it('ne dit rien sans société à créer', () => {
    expect(phrasesDuPartage({ sirets_resolus: {} }, items)).toEqual([]);
  });
});

describe('dépôt dans une société vierge (01/12)', () => {
  it('l’aperçu annonce la société remplie, sans partage de société créée', () => {
    const phrases = phrasesDuPartage(
      {
        remplit_la_societe_active: { company_id: 'v', company_name: 'Société test vierge' },
        sirets_resolus: { '11122233700011': null },
      },
      [{ item_type: 'establishment', source_ref: 'etab:1', mapped_payload: { siret: '11122233700011' } }],
    );
    expect(phrases).toEqual([
      'Ces DSN rempliront « Société test vierge » : elle prendra le nom, le SIRET, l\'adresse et la convention collective de la DSN, avec ses salariés. Aucune autre société ne sera créée.',
    ]);
  });

  it('après la validation : ce que la société vierge est devenue', () => {
    expect(phraseDeLaSocieteRemplie({ avant: 'Société test vierge', apres: 'Forge Fictive' })).toBe(
      '« Société test vierge » est devenue « Forge Fictive » : convention collective, salariés et cumuls de la DSN.',
    );
  });
});

describe('salariés importés, après la validation (01/12)', () => {
  it('dit les fiches créées au lieu de « aucun nouveau salarié »', () => {
    expect(phraseDesSalariesImportes(12)).toBe(
      '12 salariés créés, avec leur compte salarié. Les cumuls et données des mois déposés sont repris.',
    );
    expect(phraseDesSalariesImportes(1)).toMatch(/^1 salarié créé, avec son compte/);
    expect(phraseDesSalariesImportes(0)).toMatch(/^Aucun nouveau salarié/);
    expect(phraseDesSalariesImportes(undefined)).toMatch(/^Aucun nouveau salarié/);
  });
});

describe('commitReportFromSummary', () => {
  it("garde les compteurs du lot : l'écran de fin dit les salariés créés (essai du 01/12)", () => {
    const rapport = commitReportFromSummary({
      commit_report: {
        stats: { created: 16, updated: 114 },
        errors: [],
        companies: {},
        imported_employees: [],
        societe_remplie: { company_id: 'c1', avant: 'Vierge', apres: 'Établissement' },
        dsn_import_stats: { employees_created: 12, exits_created: 2 },
      },
    });
    expect(rapport?.dsn_import_stats?.employees_created).toBe(12);
    expect(phraseDesSalariesImportes(rapport?.dsn_import_stats?.employees_created)).toMatch(/^12 salariés créés/);
    expect(rapport?.societe_remplie?.apres).toBe('Établissement');
  });

  it('sans rapport, rien', () => {
    expect(commitReportFromSummary({})).toBeNull();
  });
});

describe('plusieurs établissements depuis une société vide (relecture du 01/12)', () => {
  it("l'aperçu dit que la société vide reste vide, puis les sociétés créées", () => {
    const phrases = phrasesDuPartage(
      {
        societe_vierge_non_remplie: { company_name: 'Société test vierge', etablissements: 2 },
        partage_des_societes_creees: { comptes: ['Amira'] },
        sirets_resolus: { '11122233700011': null, '11122233700029': null },
      },
      [
        { item_type: 'establishment', source_ref: 'etab:1', mapped_payload: { siret: '11122233700011', company_name: 'Atelier Nord' } },
        { item_type: 'establishment', source_ref: 'etab:2', mapped_payload: { siret: '11122233700029', company_name: 'Atelier Sud' } },
      ],
    );
    expect(phrases[0]).toMatch(/^« Société test vierge » reste vide : ces DSN portent 2 établissements/);
    expect(phrases.slice(1)).toEqual([
      'La nouvelle société Atelier Nord sera visible par : Amira.',
      'La nouvelle société Atelier Sud sera visible par : Amira.',
    ]);
  });
});

describe('avant la première paie (relecture du 01/12)', () => {
  it("dit l'effectif, les congés, les taux d'impôt et les RIB, que la DSN ne porte pas", () => {
    const texte = AVANT_LA_PREMIERE_PAIE.join(' ');
    expect(texte).toMatch(/effectif de l'année/);
    expect(texte).toMatch(/soldes de congés/);
    expect(texte).toMatch(/taux d'impôt personnalisés/);
    expect(texte).toMatch(/RIB/);
  });
});
