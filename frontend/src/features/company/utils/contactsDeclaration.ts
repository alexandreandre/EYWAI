// Contacts de la déclaration (bloc S20.G00.07) : la DSN porte un contact par
// destinataire, donc la même personne y revient autant de fois. L'écran montre
// une ligne par personne, avec ses destinataires à cocher ; à l'enregistrement,
// le serveur reçoit la même liste qu'avant, dans le même ordre.

import type { ContactDeclaration } from '@/api/dsnParametrage';

/** Libellés courts tirés de la norme (S20.G00.07.004). */
export const DESTINATAIRES: { code: string; libelle: string }[] = [
  { code: '01', libelle: 'Indemnités journalières (IJ)' },
  { code: '02', libelle: 'Fins de contrat de travail (France Travail)' },
  { code: '03', libelle: 'Statistiques (DARES, INSEE)' },
  { code: '04', libelle: 'Urssaf, MSA, assurance chômage et AGS' },
  { code: '05', libelle: 'Retraite complémentaire et autres cotisations' },
  { code: '06', libelle: 'Identification des salariés (NIR)' },
  { code: '07', libelle: 'Identification de l’établissement (SIRET)' },
  { code: '08', libelle: 'Tous les autres organismes (hors 01 à 07 et 09)' },
  { code: '09', libelle: 'Établissement qui centralise les IJ' },
];

const CODES_CONNUS = new Set(DESTINATAIRES.map((d) => d.code));

export interface DestinataireDuContact {
  code: string;
  /** Place dans la liste reçue du serveur ; null pour une case cochée à l'écran. */
  rang: number | null;
}

export interface GroupeDeContact {
  nom: string;
  email: string;
  telephone: string;
  destinataires: DestinataireDuContact[];
}

/** Une ligne par (nom, adresse, téléphone) strictement identiques. */
export function grouperContacts(contacts: ContactDeclaration[]): GroupeDeContact[] {
  const groupes = new Map<string, GroupeDeContact>();
  contacts.forEach((contact, rang) => {
    const cle = JSON.stringify([contact.nom, contact.email, contact.telephone]);
    const groupe = groupes.get(cle) ?? {
      nom: contact.nom,
      email: contact.email,
      telephone: contact.telephone,
      destinataires: [],
    };
    groupe.destinataires.push({ code: contact.code_destinataire, rang });
    groupes.set(cle, groupe);
  });
  return [...groupes.values()];
}

/**
 * Un contact par destinataire : ceux du serveur gardent leur place, ceux cochés
 * à l'écran viennent après, dans l'ordre des lignes.
 */
export function degrouperContacts(groupes: GroupeDeContact[]): ContactDeclaration[] {
  return groupes
    .flatMap((g) =>
      g.destinataires.map((d) => ({
        rang: d.rang ?? Number.MAX_SAFE_INTEGER,
        contact: { nom: g.nom, telephone: g.telephone, email: g.email, code_destinataire: d.code },
      })),
    )
    .sort((a, b) => a.rang - b.rang)
    .map((x) => x.contact);
}

export function estDestinataire(groupe: GroupeDeContact, code: string): boolean {
  return groupe.destinataires.some((d) => d.code === code);
}

/** Coche ou décoche un destinataire, sans toucher aux autres. */
export function cocherDestinataire(groupe: GroupeDeContact, code: string, coche: boolean): GroupeDeContact {
  if (coche === estDestinataire(groupe, code)) return groupe;
  return {
    ...groupe,
    destinataires: coche
      ? [...groupe.destinataires, { code, rang: null }]
      : groupe.destinataires.filter((d) => d.code !== code),
  };
}

/** Les cases d'une ligne : les neuf destinataires courants, plus tout autre code repris d'une DSN. */
export function casesDuContact(groupe: GroupeDeContact): { code: string; libelle: string }[] {
  const autres = [...new Set(groupe.destinataires.map((d) => d.code))].filter((c) => !CODES_CONNUS.has(c));
  return [
    ...DESTINATAIRES,
    ...autres.map((code) => ({ code, libelle: code ? 'Autre destinataire repris de la DSN' : 'Destinataire non précisé' })),
  ];
}

/** Une ligne ajoutée : les indemnités journalières si personne ne les a, sinon rien de coché. */
export function nouveauContact(groupes: GroupeDeContact[]): GroupeDeContact {
  const libre = !groupes.some((g) => estDestinataire(g, '01'));
  return { nom: '', email: '', telephone: '', destinataires: libre ? [{ code: '01', rang: null }] : [] };
}

/** Une ligne remplie mais sans destinataire ne partirait pas : l'écran le dit avant d'enregistrer. */
export function sansDestinataire(groupe: GroupeDeContact): boolean {
  const remplie = Boolean(groupe.nom.trim() || groupe.email.trim() || groupe.telephone.trim());
  return remplie && groupe.destinataires.length === 0;
}
