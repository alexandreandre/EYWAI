/**
 * « Valider les bulletins prêts » : la vue par mois valide en une fois ce qui
 * n'a rien à revoir. Le serveur repasse chaque bulletin par la règle de
 * validation d'un seul (à recalculer, à régénérer, alerte critique) et rend
 * ses refus avec leur raison (revue du 05/10 : valider un par un coûtait
 * 75 à 100 clics par mois).
 */

import { estBulletinImporte } from './bulletinImporte';
import { estPerime, messageARecalculer, MESSAGE_A_RECALCULER } from './bulletinARecalculer';
import { lienDeLAlerte, type LienDAlerte } from './lienDeLAlerte';
import { type LigneDuMois } from './revueDuMois';
import { enVerification } from './validesEnVerification';

export type ResultatValidationGroupee = {
  valides: string[];
  refus: Array<{ payslip_id: string; raison: string }>;
};

export type RefusNomme = { payslipId: string; nom: string; raison: string };

export const NOM_BULLETIN_INCONNU = 'Bulletin inconnu';

/** Un bulletin écarté de « Valider les bulletins prêts », nommé avec sa raison. */
export type BulletinEcarte = {
  payslipId: string;
  nom: string;
  raison: string;
  /** L'écran où se corrige l'alerte critique qui l'écarte ; absent sinon. */
  lien?: LienDAlerte;
};

export const RAISON_VERIFICATION_EN_COURS =
  'Martine vérifie encore ce bulletin (le planning a changé) : réessayez dans quelques secondes.';

export const RAISON_CORRECTION_EN_ATTENTE =
  'Une correction faite à la main ne trouve plus sa ligne : retirez-la ou reportez-la (onglet « Corriger »).';

export const RAISON_NET_NEGATIF = 'Net à payer négatif.';

/** Généré par Martine et pas encore validé : la validation groupée le regarde. */
function aValiderUnJour(ligne: LigneDuMois): boolean {
  const bulletin = ligne.bulletin;
  if (ligne.statut !== 'success' || !bulletin) return false;
  return !estBulletinImporte(bulletin) && bulletin.status !== 'valide';
}

/**
 * Pourquoi « Valider les bulletins prêts » écarte ce bulletin ; null s'il est prêt.
 *
 * VALID-PRETS (retour d'Elsa du 03/12, M1) : un simple avertissement (mutuelle
 * absente, heures sup élevées…) n'écarte plus un bulletin ; il reste « à revoir »
 * dans la liste, mais il se valide avec les autres. Une alerte critique l'écarte
 * toujours, comme un bulletin à recalculer, en vérification, à net négatif ou
 * dont le net a un écart fort avec le mois d'avant (R03, critique au serveur).
 */
export function raisonEcarte(ligne: LigneDuMois): string | null {
  const bulletin = ligne.bulletin;
  if (!aValiderUnJour(ligne) || !bulletin) return null;
  if (estPerime(bulletin)) return messageARecalculer(bulletin) ?? MESSAGE_A_RECALCULER;
  if (enVerification(bulletin)) return RAISON_VERIFICATION_EN_COURS;
  if ((bulletin.corrections_en_attente ?? 0) > 0) return RAISON_CORRECTION_EN_ATTENTE;
  const critiques = (bulletin.alertes_critiques ?? []).filter((m) => m.trim());
  if (critiques.length > 0) return `Alerte critique : ${critiques.join(' ')}`;
  const net = bulletin.net_a_payer;
  if (typeof net === 'number' && Number.isFinite(net) && net < 0) return RAISON_NET_NEGATIF;
  const ecart = ligne.ecart;
  // Sans le détail, un écart fort compte comme celui du net : on écarte plutôt que valider.
  const netFort = ecart ? (ecart.netFort ?? ecart.fort) : false;
  if (netFort) {
    const quoi = ecart?.raisonNet ?? 'Écart fort avec le mois précédent';
    return `${quoi} : ouvrez le bulletin et acquittez l’écart s’il est juste.`;
  }
  return null;
}

/** Généré, calculé par MARTINE, pas encore validé, et rien qui l'écarte (un avertissement ne l'écarte pas). */
export function estPretAValider(ligne: LigneDuMois): boolean {
  return aValiderUnJour(ligne) && raisonEcarte(ligne) === null;
}

/** Prêt, mais avec un simple avertissement : validé avec les autres, à relire si besoin. */
export function estPretAvecAvertissement(ligne: LigneDuMois): boolean {
  if (!estPretAValider(ligne)) return false;
  const alertes = ligne.alertes ?? ligne.bulletin?.warnings ?? [];
  return alertes.length > 0 || Boolean(ligne.ecart?.fort);
}

/** Une alerte critique mène à l'écran qui la corrige ; un bulletin à recalculer se refait chez lui. */
function lienDeLaRaison(ligne: LigneDuMois & { employeeId?: string | null }): LienDAlerte | null {
  const bulletin = ligne.bulletin;
  if (!bulletin || estPerime(bulletin) || enVerification(bulletin)) return null;
  const critique = (bulletin.alertes_critiques ?? []).find((m) => m.trim());
  if (!critique) return null;
  return lienDeLAlerte(bulletin.codes_des_alertes?.[critique], ligne.employeeId, bulletin);
}

/** Les bulletins écartés du mois, chacun nommé avec sa raison, dans l'ordre de la liste. */
export function bulletinsEcartes(
  lignes: ReadonlyArray<
    LigneDuMois & { payslipId?: string | null; nom: string; employeeId?: string | null }
  >
): BulletinEcarte[] {
  const ecartes: BulletinEcarte[] = [];
  for (const ligne of lignes) {
    const raison = raisonEcarte(ligne);
    if (raison === null || !ligne.payslipId) continue;
    const lien = lienDeLaRaison(ligne);
    ecartes.push({ payslipId: ligne.payslipId, nom: ligne.nom, raison, ...(lien ? { lien } : {}) });
  }
  return ecartes;
}

export function libelleEcartes(n: number): string {
  return n > 1 ? `${n} bulletins écartés : voir pourquoi` : '1 bulletin écarté : voir pourquoi';
}

/**
 * Les bulletins prêts qui restent cochés dans la confirmation. Avant Lyon (07/12),
 * le bouton validait tout ou rien : un salarié en attente d'une réponse partait
 * avec les autres, et un bulletin validé est remis.
 */
export function bulletinsChoisis(idsPrets: readonly string[], laisses: ReadonlySet<string>): string[] {
  return idsPrets.filter((id) => !laisses.has(id));
}

const sansAccents = (t: string) =>
  t
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase();

/** Les bulletins prêts à cocher, dans l'ordre de la liste du mois, réduits à ceux que la recherche trouve (mots dans tout ordre). */
export function bulletinsAProposer(
  idsPrets: readonly string[],
  nomParBulletin: Readonly<Record<string, string>>,
  recherche: string
): Array<{ id: string; nom: string }> {
  const mots = sansAccents(recherche).split(/\s+/).filter(Boolean);
  return idsPrets
    .map((id) => ({ id, nom: nomParBulletin[id] ?? NOM_BULLETIN_INCONNU }))
    .filter(({ nom }) => mots.every((mot) => sansAccents(nom).includes(mot)));
}

export function libelleBoutonValider(n: number): string {
  return `Valider les bulletins prêts (${n})`;
}

function bulletins(n: number, participe: string): string {
  return n > 1 ? `${n} bulletins ${participe}s` : `${n} bulletin ${participe}`;
}

export function resumeValidationGroupee(
  resultat: ResultatValidationGroupee,
  nomParBulletin: Readonly<Record<string, string>>
): { titre: string; refus: RefusNomme[]; valides: string[] } {
  const nValides = resultat.valides.length;
  const nRefus = resultat.refus.length;
  const valides = nValides > 0 ? bulletins(nValides, 'validé') : 'Aucun bulletin validé';
  const titre =
    nRefus === 0
      ? `${valides}.`
      : `${valides}, ${nRefus} refusé${nRefus > 1 ? 's' : ''} : ouvrez-${nRefus > 1 ? 'les' : 'le'} pour corriger.`;
  return {
    titre,
    valides: resultat.valides.map((id) => nomParBulletin[id] ?? NOM_BULLETIN_INCONNU),
    refus: resultat.refus.map((r) => ({
      payslipId: r.payslip_id,
      nom: nomParBulletin[r.payslip_id] ?? NOM_BULLETIN_INCONNU,
      raison: r.raison,
    })),
  };
}

/**
 * Pourquoi « Valider les bulletins prêts » est grisé : le bouton ne disparaît
 * plus, il dit ce qui manque (revue DA du 03/11, « boutons grisés avec raison »).
 */
export function raisonRienAValider(lignes: ReadonlyArray<LigneDuMois>, enChargement: boolean): string {
  if (enChargement) return 'Chargement des bulletins du mois…';
  let attendus = 0;
  let ecartes = 0;
  let aGenerer = 0;
  for (const ligne of lignes) {
    if (ligne.statut === 'unavailable') continue;
    attendus += 1;
    const bulletin = ligne.bulletin;
    if (ligne.statut !== 'success' || !bulletin) {
      aGenerer += 1;
      continue;
    }
    if (raisonEcarte(ligne) !== null) ecartes += 1;
  }
  if (attendus === 0) return 'Aucun bulletin attendu ce mois-ci.';
  const morceaux = [
    ecartes > 0 ? `${ecartes} ${ecartes > 1 ? 'écartés' : 'écarté'}` : null,
    aGenerer > 0 ? `${aGenerer} à générer` : null,
  ].filter((m): m is string => m !== null);
  if (morceaux.length === 0) return 'Tous les bulletins du mois sont validés.';
  return `Aucun bulletin prêt à valider : ${morceaux.join(', ')}.`;
}
