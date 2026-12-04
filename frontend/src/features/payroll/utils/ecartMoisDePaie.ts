/**
 * Le mois affiché comparé à la paie en cours (séance du 04/12 : la fiche
 * s'ouvrait sur décembre pendant la paie de novembre, sans que rien ne le dise).
 */
import type { MoisDePaie } from './moisDePaie';

function nomDuMois(mois: MoisDePaie, avecAnnee: boolean): string {
  const nom = new Date(mois.year, mois.month - 1, 1).toLocaleString('fr-FR', { month: 'long' });
  return avecAnnee ? `${nom} ${mois.year}` : nom;
}

export type PhrasesMoisDePaie = {
  /** « Paie de novembre 2026 » : la paie en cours, en tête du calendrier. */
  etiquette: string;
  /** Le mois affiché n'est pas celui de la paie en cours ; sinon `null`. */
  ecart: string | null;
  /** Libellé du bouton qui ramène sur la paie en cours ; sinon `null`. */
  revenir: string | null;
};

export function phrasesMoisDePaie(affiche: MoisDePaie, enCours: MoisDePaie): PhrasesMoisDePaie {
  const etiquette = `Paie de ${nomDuMois(enCours, true)}`;
  if (affiche.year === enCours.year && affiche.month === enCours.month) {
    return { etiquette, ecart: null, revenir: null };
  }
  // L'année n'est dite que si les deux mois ne sont pas de la même année.
  const avecAnnee = affiche.year !== enCours.year;
  return {
    etiquette,
    ecart: `Vous êtes sur ${nomDuMois(affiche, avecAnnee)}, la paie en cours est ${nomDuMois(enCours, avecAnnee)}.`,
    revenir: `Revenir à ${nomDuMois(enCours, avecAnnee)}`,
  };
}
