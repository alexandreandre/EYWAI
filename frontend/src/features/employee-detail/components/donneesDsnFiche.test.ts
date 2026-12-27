import { describe, expect, it } from 'vitest';

import { MOTIFS_RECOURS_CDD, NIVEAUX_DIPLOME_PREPARE } from '@/constants/dsnFiche';
import { employeeProfileEditSchema } from '@/features/employee-detail/components/employeeProfileEditSchema';
import {
  buildDefaultValues,
  buildUpdatePayload,
} from '@/features/employee-detail/components/employeeProfileFormUtils';
import type { Employee } from '@/features/employee-detail/types';

/** Reprise posée par le chargeur DSN : rien ne doit s'en perdre à l'enregistrement. */
const repriseChargee = {
  pas_type: '01',
  pas_identifiant: '123456789',
  smic_retenu: '1801.80',
};
const affiliations = [{ id_affiliation: '1', id_contrat: '2', option: 'ISO', population: '00' }];

function fiche(surcharges: Partial<Employee> & Record<string, unknown> = {}): Employee {
  return {
    id: 'e-fictif',
    first_name: 'Lucie',
    last_name: 'Imaginaire',
    contract_type: 'CDD',
    contract_end_date: '2027-02-28',
    statut: 'Non-Cadre',
    hire_date: '2026-09-01',
    specificites_paie: {
      mutuelle: { adhesion: true, mutuelle_type_ids: ['m1'] },
      prevoyance: { adhesion: false },
      affiliations_psc: affiliations,
      dsn_reprise: repriseChargee,
    },
    ...surcharges,
  } as Employee;
}

describe('motif de recours et niveau de diplôme sur la fiche', () => {
  it('relit ce que la fiche porte déjà', () => {
    const valeurs = buildDefaultValues(
      fiche({
        specificites_paie: { dsn_reprise: { motif_recours: '02', niveau_diplome_prepare: '05' } },
      }),
    );
    expect(valeurs.specificites_paie.dsn_reprise).toEqual({
      motif_recours: '02',
      niveau_diplome_prepare: '05',
      // Celle du contrat : passer la fiche en apprentissage ne la fait pas disparaître.
      date_fin_contrat: '2027-02-28',
    });
  });

  it('un CDD enregistre son motif sans rien perdre de la reprise ni des affiliations', () => {
    const employe = fiche();
    const valeurs = buildDefaultValues(employe);
    valeurs.specificites_paie.dsn_reprise = { motif_recours: '02', niveau_diplome_prepare: '', date_fin_contrat: '' };
    const payload = buildUpdatePayload(valeurs, employe);
    expect(payload.specificites_paie?.dsn_reprise).toEqual({ ...repriseChargee, motif_recours: '02' });
    expect(payload.specificites_paie?.affiliations_psc).toEqual(affiliations);
  });

  it('un apprenti enregistre son niveau de diplôme préparé', () => {
    const employe = fiche({ contract_type: 'Apprentissage' });
    const valeurs = buildDefaultValues(employe);
    valeurs.specificites_paie.dsn_reprise = { motif_recours: '', niveau_diplome_prepare: '05', date_fin_contrat: '' };
    const payload = buildUpdatePayload(valeurs, employe);
    expect(payload.specificites_paie?.dsn_reprise).toEqual({
      ...repriseChargee,
      niveau_diplome_prepare: '05',
    });
  });

  it('un apprenti enregistre la date de fin prévue de son contrat pour la DSN', () => {
    const employe = fiche({ contract_type: 'Apprentissage', contract_end_date: null });
    const valeurs = buildDefaultValues(employe);
    valeurs.specificites_paie.dsn_reprise = {
      motif_recours: '',
      niveau_diplome_prepare: '05',
      date_fin_contrat: '2028-08-31',
    };
    const payload = buildUpdatePayload(valeurs, employe);
    expect(payload.specificites_paie?.dsn_reprise).toEqual({
      ...repriseChargee,
      niveau_diplome_prepare: '05',
      date_fin_contrat: '2028-08-31',
    });
  });

  it('la date de fin du cabinet (JJMMAAAA) se relit en date et reste telle quelle sans changement', () => {
    const employe = fiche({
      contract_type: 'Apprentissage',
      contract_end_date: null,
      specificites_paie: { dsn_reprise: { ...repriseChargee, date_fin_contrat: '31082028' } },
    });
    const valeurs = buildDefaultValues(employe);
    expect(valeurs.specificites_paie.dsn_reprise.date_fin_contrat).toBe('2028-08-31');
    const payload = buildUpdatePayload(valeurs, employe);
    expect(payload.contract_end_date).toBeNull();
    expect(payload.specificites_paie?.dsn_reprise).toEqual({
      ...repriseChargee,
      date_fin_contrat: '31082028',
    });
    // La date saisie, elle, va aux deux endroits ; vidée, elle part des deux.
    valeurs.specificites_paie.dsn_reprise.date_fin_contrat = '2028-07-31';
    const saisie = buildUpdatePayload(valeurs, employe);
    expect(saisie.contract_end_date).toBe('2028-07-31');
    expect(saisie.specificites_paie?.dsn_reprise).toMatchObject({ date_fin_contrat: '2028-07-31' });
    valeurs.specificites_paie.dsn_reprise.date_fin_contrat = '';
    const videe = buildUpdatePayload(valeurs, employe);
    expect(videe.contract_end_date).toBeNull();
    expect(videe.specificites_paie?.dsn_reprise).toMatchObject({ date_fin_contrat: null });
  });

  it("enregistrer la fiche d'un apprenti garde la fin de son contrat, que la paie lit", () => {
    const employe = fiche({
      contract_type: 'Apprentissage',
      contract_end_date: '2027-01-08',
      specificites_paie: { dsn_reprise: { ...repriseChargee, date_fin_contrat: '08012027' } },
    });
    const valeurs = buildDefaultValues(employe);
    const payload = buildUpdatePayload(valeurs, employe);
    expect(payload.contract_end_date).toBe('2027-01-08');
    expect(payload.specificites_paie?.dsn_reprise).toEqual({ ...repriseChargee, date_fin_contrat: '08012027' });

    valeurs.specificites_paie.dsn_reprise.date_fin_contrat = '2027-02-28';
    const corrige = buildUpdatePayload(valeurs, employe);
    expect(corrige.contract_end_date).toBe('2027-02-28');
    expect(corrige.specificites_paie?.dsn_reprise).toMatchObject({ date_fin_contrat: '2027-02-28' });
  });

  it("la fin d'un apprenti connue du seul contrat s'affiche, sans se recopier dans la reprise", () => {
    const employe = fiche({ contract_type: 'Apprentissage' });
    const valeurs = buildDefaultValues(employe);
    expect(valeurs.specificites_paie.dsn_reprise.date_fin_contrat).toBe('2027-02-28');
    const payload = buildUpdatePayload(valeurs, employe);
    expect(payload.contract_end_date).toBe('2027-02-28');
    expect(payload.specificites_paie?.dsn_reprise).toEqual(repriseChargee);
  });

  it("une fin reprise d'avant le début du contrat ne s'affiche pas, comme dans la DSN", () => {
    for (const dates of [
      { date_fin_contrat: '31082025' },
      { date_fin_contrat: '30112026', date_debut_contrat: '2026-12-01' },
    ]) {
      const perimee = { ...repriseChargee, ...dates };
      const employe = fiche({
        contract_type: 'Apprentissage',
        contract_end_date: null,
        specificites_paie: { dsn_reprise: perimee },
      });
      const valeurs = buildDefaultValues(employe);
      expect(valeurs.specificites_paie.dsn_reprise.date_fin_contrat).toBe('');
      const payload = buildUpdatePayload(valeurs, employe);
      expect(payload.contract_end_date).toBeNull();
      expect(payload.specificites_paie?.dsn_reprise).toEqual(perimee);
    }
  });

  it("enregistrer sans rien changer n'écrit jamais la date de la reprise sur le contrat", () => {
    for (const contract_type of [
      'CDI', 'CDD', 'Stage', 'Portage salarial', 'Apprentissage', 'Contrat de professionnalisation',
    ]) {
      const reprise = { ...repriseChargee, date_fin_contrat: '31082027' };
      const employe = fiche({
        contract_type,
        contract_end_date: null,
        specificites_paie: { dsn_reprise: reprise },
      });
      const payload = buildUpdatePayload(buildDefaultValues(employe), employe);
      expect(payload.contract_end_date).toBeNull();
      expect(payload.specificites_paie?.dsn_reprise).toEqual(reprise);
    }
  });

  it("une fiche qui passe en apprentissage montre la fin que la DSN déclare", () => {
    const employe = fiche({
      contract_type: 'CDI',
      contract_end_date: null,
      specificites_paie: { dsn_reprise: { ...repriseChargee, date_fin_contrat: '31082027' } },
    });
    expect(buildDefaultValues(employe).specificites_paie.dsn_reprise.date_fin_contrat).toBe('2027-08-31');
  });

  it("un CDD qui devient un apprentissage garde sa date de fin", () => {
    const employe = fiche();
    const valeurs = buildDefaultValues(employe);
    valeurs.contract_type = 'Apprentissage';
    expect(buildUpdatePayload(valeurs, employe).contract_end_date).toBe('2027-02-28');
  });

  it("un type sans champ de fin à l'écran garde la date enregistrée, sauf s'il change", () => {
    const employe = fiche({ contract_type: 'Portage salarial' });
    const valeurs = buildDefaultValues(employe);
    expect(buildUpdatePayload(valeurs, employe).contract_end_date).toBe('2027-02-28');
    valeurs.contract_type = 'CDI';
    expect(buildUpdatePayload(valeurs, employe).contract_end_date).toBeNull();
  });

  it('un contrat de professionnalisation garde sa date de fin, un CDI la perd', () => {
    const pro = fiche({ contract_type: 'Contrat de professionnalisation' });
    expect(buildUpdatePayload(buildDefaultValues(pro), pro).contract_end_date).toBe('2027-02-28');
    const cdi = fiche({ contract_type: 'CDI' });
    expect(buildUpdatePayload(buildDefaultValues(cdi), cdi).contract_end_date).toBeNull();
  });

  it('un CDD ne range pas de date de fin dans la reprise : la sienne est sur le contrat', () => {
    const employe = fiche({
      specificites_paie: { dsn_reprise: { ...repriseChargee, date_fin_contrat: '18122026' } },
    });
    const valeurs = buildDefaultValues(employe);
    valeurs.specificites_paie.dsn_reprise.date_fin_contrat = '';
    const payload = buildUpdatePayload(valeurs, employe);
    expect(payload.specificites_paie?.dsn_reprise).toEqual({
      ...repriseChargee,
      date_fin_contrat: '18122026',
    });
  });

  it('un champ masqué (CDI) ne touche pas la reprise', () => {
    const employe = fiche({
      contract_type: 'CDI',
      specificites_paie: { dsn_reprise: { ...repriseChargee, motif_recours: '01' } },
    });
    const valeurs = buildDefaultValues(employe);
    valeurs.specificites_paie.dsn_reprise = { motif_recours: '', niveau_diplome_prepare: '06', date_fin_contrat: '' };
    const payload = buildUpdatePayload(valeurs, employe);
    expect(payload.specificites_paie?.dsn_reprise).toEqual({ ...repriseChargee, motif_recours: '01' });
  });

  it('vider le motif d’un CDD l’efface (null, le serveur fusionne)', () => {
    const employe = fiche({
      specificites_paie: { dsn_reprise: { ...repriseChargee, motif_recours: '01' } },
    });
    const valeurs = buildDefaultValues(employe);
    valeurs.specificites_paie.dsn_reprise = { motif_recours: '', niveau_diplome_prepare: '', date_fin_contrat: '' };
    const payload = buildUpdatePayload(valeurs, employe);
    expect(payload.specificites_paie?.dsn_reprise).toEqual({ ...repriseChargee, motif_recours: null });
  });

  it('une fiche sans reprise ni saisie ne reçoit pas de reprise vide', () => {
    const employe = fiche({ specificites_paie: { mutuelle: { adhesion: false } } });
    const payload = buildUpdatePayload(buildDefaultValues(employe), employe);
    expect(payload.specificites_paie).not.toHaveProperty('dsn_reprise');
  });

  it('les listes viennent du cahier technique, sans les codes interdits pour un CDD', () => {
    const motifs = MOTIFS_RECOURS_CDD.map((m) => m.code);
    expect(motifs).toEqual(['01', '02', '03', '04', '05', '06', '07', '08', '09', '10', '12', '13']);
    expect(NIVEAUX_DIPLOME_PREPARE.map((n) => n.code)).toEqual(['03', '04', '05', '06', '07', '08']);
  });
});

describe('code PCS-ESE sur la fiche', () => {
  const classificationDsn = {
    pcs: '674a',
    idcc: '0292',
    coefficient: 700,
    code_statut_dsn: '06',
    numero_contrat_dsn: '00004',
  };

  it('se relit depuis la classification', () => {
    const valeurs = buildDefaultValues(fiche({ classification_conventionnelle: classificationDsn }));
    expect(valeurs.code_pcs).toBe('674a');
  });

  it('se fusionne dans la classification sans rien perdre', () => {
    const employe = fiche({ classification_conventionnelle: classificationDsn });
    const valeurs = buildDefaultValues(employe);
    valeurs.code_pcs = '381b';
    const payload = buildUpdatePayload(valeurs, employe);
    expect(payload.classification_conventionnelle).toEqual({ ...classificationDsn, pcs: '381b' });
  });

  it('se pose sur une fiche sans convention ni classification', () => {
    const employe = fiche({ classification_conventionnelle: null, collective_agreement_id: null });
    const valeurs = buildDefaultValues(employe);
    valeurs.code_pcs = '674a';
    const payload = buildUpdatePayload(valeurs, employe);
    expect(payload.classification_conventionnelle).toEqual({ pcs: '674a' });
  });

  it('inchangé et sans convention, la classification n’est pas envoyée', () => {
    const employe = fiche({ classification_conventionnelle: classificationDsn, collective_agreement_id: null });
    const payload = buildUpdatePayload(buildDefaultValues(employe), employe);
    expect(payload).not.toHaveProperty('classification_conventionnelle');
  });

  it('se valide au format PCS-ESE : trois chiffres et une lettre minuscule', () => {
    const champ = employeeProfileEditSchema.innerType().shape.code_pcs;
    expect(champ.safeParse('674a').success).toBe(true);
    expect(champ.safeParse('').success).toBe(true);
    expect(champ.safeParse('674A').success).toBe(false);
    expect(champ.safeParse('67a').success).toBe(false);
    expect(champ.safeParse('6741').success).toBe(false);
  });

  it('accepte 9999, « profession non connue ou non communiquée » de la table DSN', () => {
    const champ = employeeProfileEditSchema.innerType().shape.code_pcs;
    expect(champ.safeParse('9999').success).toBe(true);
    expect(champ.safeParse('9998').success).toBe(false);
  });
});
