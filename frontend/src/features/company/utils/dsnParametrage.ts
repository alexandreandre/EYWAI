// Réglages DSN : passage entre l'écran et l'API, et phrase sur l'Urssaf.

import type { ParametrageDsn, ParametrageDsnUpdate } from '@/api/dsnParametrage';

export type Formulaire = Required<ParametrageDsnUpdate>;

export const CHAMPS_EMETTEUR: { cle: keyof Formulaire; libelle: string; aide?: string }[] = [
  { cle: 'emetteur_siren', libelle: 'SIREN de l’émetteur', aide: '9 chiffres' },
  { cle: 'emetteur_nic', libelle: 'NIC de l’émetteur', aide: '5 chiffres' },
  { cle: 'emetteur_raison_sociale', libelle: 'Raison sociale de l’émetteur' },
  { cle: 'emetteur_rue', libelle: 'Rue' },
  { cle: 'emetteur_code_postal', libelle: 'Code postal' },
  { cle: 'emetteur_ville', libelle: 'Ville' },
];

export const CHAMPS_CONTACT: { cle: keyof Formulaire; libelle: string }[] = [
  { cle: 'contact_emetteur_nom', libelle: 'Nom du contact' },
  { cle: 'contact_emetteur_email', libelle: 'Adresse électronique' },
  { cle: 'contact_emetteur_telephone', libelle: 'Téléphone' },
];

export const CHAMPS_URSSAF: { cle: 'urssaf_siret' | 'urssaf_iban' | 'urssaf_bic'; libelle: string; aide: string }[] = [
  { cle: 'urssaf_siret', libelle: 'SIRET de l’Urssaf', aide: '14 chiffres' },
  { cle: 'urssaf_iban', libelle: 'IBAN du compte prélevé', aide: 'FR76…' },
  { cle: 'urssaf_bic', libelle: 'BIC', aide: '8 ou 11 caractères' },
];

/**
 * Champs envoyés au serveur : tout le formulaire, contacts vides retirés.
 * L'Urssaf ne part que si elle a été touchée : renvoyer un SIRET lu sur la
 * fiche société créerait un versement que personne n'a saisi.
 */
export function versLaRequete(form: Formulaire, initial?: Formulaire): ParametrageDsnUpdate {
  const requete: ParametrageDsnUpdate = {
    ...form,
    contacts_declaration: form.contacts_declaration.filter(
      (c) => c.nom.trim() || c.email.trim() || c.telephone.trim(),
    ),
  };
  const urssafInchangee =
    initial !== undefined && CHAMPS_URSSAF.every(({ cle }) => form[cle].trim() === initial[cle].trim());
  if (urssafInchangee) {
    for (const { cle } of CHAMPS_URSSAF) delete requete[cle];
  }
  return requete;
}

export function depuisLeServeur(p: ParametrageDsn): Formulaire {
  return {
    emetteur_siren: p.emetteur_siren,
    emetteur_nic: p.emetteur_nic,
    emetteur_raison_sociale: p.emetteur_raison_sociale,
    emetteur_rue: p.emetteur_rue,
    emetteur_code_postal: p.emetteur_code_postal,
    emetteur_ville: p.emetteur_ville,
    contact_emetteur_nom: p.contact_emetteur_nom,
    contact_emetteur_email: p.contact_emetteur_email,
    contact_emetteur_telephone: p.contact_emetteur_telephone,
    naf: p.naf,
    idcc: p.idcc,
    contacts_declaration: p.contacts_declaration.map((c) => ({ ...c })),
    urssaf_siret: p.urssaf_siret ?? '',
    urssaf_iban: p.urssaf_iban ?? '',
    urssaf_bic: p.urssaf_bic ?? '',
  };
}

/** D'où vient le SIRET de l'Urssaf destinataire, en mots. */
export function phraseUrssaf(p: Pick<ParametrageDsn, 'urssaf_siret' | 'urssaf_source'>): string {
  if (!p.urssaf_siret) {
    return 'Urssaf destinataire inconnue : reprenez une DSN déposée, ou saisissez ci-dessous le SIRET de votre Urssaf (14 chiffres).';
  }
  const origine =
    p.urssaf_source === 'reprise_dsn'
      ? 'repris de la DSN déposée'
      : p.urssaf_source === 'saisie'
        ? 'saisi dans Martine'
        : 'pris sur la fiche société';
  return `Urssaf destinataire : SIRET ${p.urssaf_siret}, ${origine}.`;
}
