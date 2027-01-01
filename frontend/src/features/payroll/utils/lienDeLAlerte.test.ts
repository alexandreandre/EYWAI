import { describe, expect, it } from 'vitest';

import { trouverReglage } from '@/features/company/lib/indexDesReglages';
import { isPayrollFocusAllowed } from '@/lib/payrollFocus';
import { lienDeLAlerte } from './lienDeLAlerte';

const OCTOBRE = { year: 2026, month: 10 };

/** Les codes réellement portés par les bulletins d'octobre à décembre 2026. */
const CODES_VUS = [
  'mutuelle_absente_ou_dispense',
  'mois_passe_recalcule_fiche_du_jour',
  'ecart_ouverture_reduction_generale',
  'dixieme_conges_a_verifier',
  'jours_sans_heure_d_arrivee',
  'variables_auto_a_verifier',
  'conges_a_informer_apres_arret',
  'cc_salaire_sous_minimum',
  'planning_apres_sortie_ecarte',
  'mois_sans_pointage',
  'forfait_reduit_planning_plein',
  'mi_temps_therapeutique_paye',
  'rtt_au_dela_du_solde',
  'conge_au_dela_du_solde',
  'maintien_arret_reporte',
  'arret_sans_demande',
  'pret_employeur_retenue_partielle',
  'prevoyance_plasturgie_absente',
  'saisie_soldee',
  'temps_partiel_heures_complementaires_limite',
  'net_a_payer_negatif',
  'R03',
  'R09',
  'premier_mai_travaille',
  'avance_retenue_faute_de_net',
  'recuperation_non_prise_au_depart',
  'jour_solidarite_autre_annee',
];

describe('lien d’une alerte vers l’écran qui la corrige', () => {
  it('mutuelle, prévoyance, IBAN, minimum conventionnel : la fiche, formulaire ouvert', () => {
    for (const code of [
      'mutuelle_absente_ou_dispense',
      'prevoyance_cadre_absente',
      'iban_a_verifier',
      'cc_salaire_sous_minimum',
    ]) {
      expect(lienDeLAlerte(code, 'e1', OCTOBRE)).toEqual({
        href: '/employees/e1?modifier=fiche',
        libelle: 'Corriger sur la fiche',
      });
    }
  });

  it('heures, pointages, jours posés : le calendrier du salarié, au mois du bulletin', () => {
    for (const code of [
      'jours_sans_heure_d_arrivee',
      'mois_sans_pointage',
      'planning_apres_sortie_ecarte',
      'rtt_au_dela_du_solde',
      'temps_partiel_heures_complementaires_limite',
      'R08',
      'R09',
    ]) {
      expect(lienDeLAlerte(code, 'e1', OCTOBRE)).toEqual({
        href: '/employees/e1?tab=calendrier&month=2026-10',
        libelle: 'Corriger au calendrier',
      });
    }
  });

  it('primes du mois et net négatif : Primes et autres, au mois du bulletin', () => {
    for (const code of ['variables_auto_a_verifier', 'net_a_payer_negatif', 'ppv_plafond_annuel', 'R06']) {
      expect(lienDeLAlerte(code, 'e1', OCTOBRE)?.href).toBe('/employees/e1?tab=saisie&month=2026-10');
    }
  });

  it('le lien ouvre l’écran que le message nomme : la page Primes', () => {
    for (const code of [
      'premier_mai_travaille',
      'cet_a_payer_au_depart',
      'repos_compensateur_du_au_depart',
      'solde_modulation_a_verifier_au_depart',
      'sortie_sans_indemnite_conges',
      'rachat_de_jours_sans_nombre',
      'ij_prevoyance_prime_libre',
    ]) {
      expect(lienDeLAlerte(code, 'e1', OCTOBRE)?.href, code).toBe('/employees/e1?tab=saisie&month=2026-10');
    }
  });

  it('un arrêt ou des IJ : Arrêts & IJ, au mois du bulletin, avec le salarié', () => {
    for (const code of ['arret_sans_demande', 'arret_sans_type', 'arrets_illisibles', 'maintien_sans_ijss_deduites']) {
      expect(lienDeLAlerte(code, 'e1', OCTOBRE), code).toEqual({
        href: '/suivi-ijss?employee=e1&month=2026-10',
        libelle: 'Voir Arrêts & IJ',
      });
    }
  });

  it('avances et récupération : chacun son écran', () => {
    expect(lienDeLAlerte('avance_retenue_faute_de_net', 'e1', OCTOBRE)?.href).toBe('/salary-advances');
    expect(lienDeLAlerte('recuperation_non_prise_au_depart', 'e1', OCTOBRE)?.href).toBe('/suivi-temps-travail');
  });

  it('dixième et soldes : les soldes de congés ; sans mois, l’onglet seul', () => {
    expect(lienDeLAlerte('dixieme_conges_a_verifier', 'e1')?.href).toBe('/employees/e1?tab=solde-conges');
  });

  it.each([
    ['effectif_annee_non_saisi', 'Effectif retenu pour les seuils en'],
    ['taux_at_mp_manquant', 'Taux AT/MP (%)'],
    ['vm_ecart_taux', 'Taux Versement Mobilité (VM)'],
    ['jour_solidarite_autre_annee', "Journée de solidarité (date de l'année en cours)"],
    ['modulation_periode_semaines_entieres', 'Arrêté de la période de paie'],
  ])('%s : la case exacte, qui existe dans les réglages de la société', (code, case_) => {
    const lien = new URL(lienDeLAlerte(code, null)?.href ?? '', 'https://martine.test');
    expect(lien.pathname).toBe('/company');
    expect(trouverReglage(lien.searchParams.get('reglage') ?? '')?.libelle).toBe(case_);
  });

  it('taux d’impôt trop ancien : l’écran où se dépose le compte rendu de la DGFiP', () => {
    expect(lienDeLAlerte('pas_taux_perime_grille', 'e1', OCTOBRE)?.href).toBe('/taux-pas');
  });

  it('SMIC, plafond, grille de l’impôt : le suivi des taux, pas la société', () => {
    for (const code of ['smic_reference_reduction_absent', 'plafond_ss_base_differe', 'pas_grille_sans_date_d_effet']) {
      expect(lienDeLAlerte(code, 'e1')?.href, code).toBe('/rates');
    }
  });

  it('un code inconnu ou absent mène à la fiche : jamais une alerte sans lien', () => {
    for (const code of ['alerte_de_demain', '', null, 'R03']) {
      expect(lienDeLAlerte(code, 'e1', OCTOBRE)).toEqual({
        href: '/employees/e1',
        libelle: 'Ouvrir sa fiche',
      });
    }
  });

  it('chaque alerte vue sur nos bulletins a un lien, ouvert aussi en mode paie', () => {
    for (const code of CODES_VUS) {
      const lien = lienDeLAlerte(code, 'e1', OCTOBRE);
      expect(lien, code).not.toBeNull();
      expect(isPayrollFocusAllowed(lien!.href), code).toBe(true);
    }
  });

  it('sans salarié connu, pas de lien vers une fiche', () => {
    expect(lienDeLAlerte('mutuelle_absente_ou_dispense', null)).toBeNull();
  });
});
