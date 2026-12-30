/**
 * Index unique des réglages de la page société : une entrée par case, avec ce
 * qu'elle fait et ce qu'elle change sur le bulletin ou la DSN.
 *
 * Deux lecteurs : la recherche en haut de la page, et le PDF « Les paramètres de
 * Martine, case par case ». `indexDesReglages.test.ts` refuse une carte sans
 * entrée et un libellé qui n'est plus à l'écran : changer une case, c'est
 * changer sa ligne ici.
 */
import {
  CARTES_CONVENTION,
  CARTES_FICHE,
} from "./reglages/ficheEtConvention";
import { CARTES_DECLARATIONS, CARTES_TAUX } from "./reglages/tauxEtDeclarations";
import { CARTES_FERIES_CONGES, CARTES_ORGANISATION, CARTES_POINTAGES } from "./reglages/tempsDeTravail";
import { CARTES_DISPOSITIFS } from "./reglages/dispositifsEtPrimes";
import { CARTES_PLANNING, CARTES_VARIABLES } from "./reglages/planningEtVariables";
import { CARTES_MAINTIEN } from "./reglages/maintien";
import {
  CARTES_DOCUMENTS,
  CARTES_MUTUELLE,
  CARTES_UTILISATEURS,
} from "./reglages/mutuelleDocumentsUtilisateurs";
import type { CarteDeReglages, OngletDeReglages, Reglage, SousSection } from "./reglages/types";
import type { PayrollSectionKey } from "@/features/company/components/PayrollSettingsSection";

export type { CarteDeReglages, OngletDeReglages, Reglage, SousSection } from "./reglages/types";

/** Dans l'ordre de l'écran, onglet par onglet. */
export const CARTES_DE_REGLAGES: CarteDeReglages[] = [
  ...CARTES_FICHE,
  ...CARTES_CONVENTION,
  ...CARTES_TAUX,
  ...CARTES_DECLARATIONS,
  ...CARTES_FERIES_CONGES,
  ...CARTES_ORGANISATION,
  ...CARTES_POINTAGES,
  ...CARTES_DISPOSITIFS,
  ...CARTES_PLANNING,
  ...CARTES_VARIABLES,
  ...CARTES_MAINTIEN,
  ...CARTES_MUTUELLE,
  ...CARTES_DOCUMENTS,
  ...CARTES_UTILISATEURS,
];

export const LIBELLES_ONGLETS: Record<OngletDeReglages, string> = {
  fiche: "Fiche entreprise",
  paie: "Paramètres paie",
  mutuelle: "Mutuelle et prévoyance",
  modeles: "Bibliothèque de documents",
  utilisateurs: "Utilisateurs",
};

export const TITRES_SECTIONS: Record<PayrollSectionKey, string> = {
  "convention-collective": "Convention collective",
  "taux-paie": "Taux et période de paie",
  declarations: "Déclarations",
  mutuelle: "Mutuelle & complémentaire santé",
  "temps-travail": "Temps de travail",
  exoneration: "Dispositifs d'exonération",
  "dialogue-social": "Dialogue social",
  "primes-distinctions": "Primes et distinctions",
  oeth: "OETH / DOETH",
  planning: "Planning & primes équipe",
  "variables-paie": "Variables de paie",
  avance: "Avancé",
};

export const TITRES_SOUS_SECTIONS: Record<SousSection, string> = {
  "feries-conges": "Jours fériés & congés",
  organisation: "Organisation du temps & compte d'heures",
  pointages: "Pointages & imports",
};

export interface EntreeDeLIndex extends Reglage {
  carte: CarteDeReglages;
  /** Onglet, section, sous-section, carte, puis fenêtre ou onglet de la carte. */
  chemin: string[];
}

export function cheminDeLaCarte(carte: CarteDeReglages): string[] {
  return [
    LIBELLES_ONGLETS[carte.onglet],
    ...(carte.section ? [TITRES_SECTIONS[carte.section]] : []),
    ...(carte.sousSection ? [TITRES_SOUS_SECTIONS[carte.sousSection]] : []),
    carte.titre,
  ].filter((etape, i, tout) => etape !== tout[i - 1]);
}

export const ENTREES_DE_L_INDEX: EntreeDeLIndex[] = CARTES_DE_REGLAGES.flatMap((carte) => {
  const chemin = cheminDeLaCarte(carte);
  return carte.reglages.map((reglage) => ({
    ...reglage,
    carte,
    chemin: reglage.groupe ? [...chemin, reglage.groupe] : chemin,
  }));
});

/** La case d'un lien « /company?…&reglage=<carte>.<libellé> » (voir `lienVersReglage`). */
export function trouverReglage(demande: string): EntreeDeLIndex | null {
  return ENTREES_DE_L_INDEX.find((e) => `${e.carte.id}.${e.libelle}` === demande) ?? null;
}

// ---------------------------------------------------------------------------
// Recherche

/** Sans accents, sans casse, apostrophes et tirets ramenés à des espaces. */
export function normaliser(texte: string): string {
  return texte
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/œ/g, "oe")
    .replace(/[^a-z0-9%,.]+/g, " ")
    .replace(/[.,](?!\d)/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

const MOTS_VIDES = new Set([
  "a", "au", "aux", "avec", "ce", "ces", "d", "dans", "de", "des", "du", "en", "et", "je", "l",
  "la", "le", "les", "mes", "mon", "ma", "ou", "par", "pour", "qu", "que", "qui", "s", "sa",
  "se", "ses", "son", "sur", "un", "une",
]);

/** « primes » trouve « prime » : la marque du pluriel ne compte pas. */
const singulier = (mot: string) => (mot.length > 3 ? mot.replace(/[sx]$/, "") : mot);

const enMots = (texte: string) => normaliser(texte).split(" ").filter(Boolean).map(singulier);

export function motsDeLaRequete(requete: string): string[] {
  const mots = enMots(requete);
  const utiles = mots.filter((mot) => !MOTS_VIDES.has(mot));
  return utiles.length > 0 ? utiles : mots;
}

const CHAMPS_ET_POIDS = [
  ["libelle", 100],
  ["motsCles", 60],
  ["carte", 40],
  ["chemin", 20],
  ["texte", 8],
] as const;

type Champ = (typeof CHAMPS_ET_POIDS)[number][0];

const ENTREES_EN_MOTS = ENTREES_DE_L_INDEX.map((entree) => ({
  entree,
  champs: {
    libelle: enMots(entree.libelle),
    motsCles: enMots((entree.motsCles ?? []).join(" ")),
    carte: enMots(entree.carte.titre),
    chemin: enMots(entree.chemin.join(" ")),
    texte: enMots([entree.fait, entree.effet, entree.quand ?? ""].join(" ")),
  } satisfies Record<Champ, string[]>,
}));

/** Points d'un mot dans une entrée ; 0 s'il n'y est pas. Un début de mot suffit. */
function pointsDuMot(mot: string, champs: Record<Champ, string[]>): number {
  let points = 0;
  for (const [champ, poids] of CHAMPS_ET_POIDS) {
    const mots = champs[champ];
    if (mots.includes(mot)) points = Math.max(points, poids);
    else if (mots.some((m) => m.startsWith(mot))) points = Math.max(points, poids * 0.7);
  }
  return points;
}

export interface ContexteDeRecherche {
  /** L'onglet « Utilisateurs » est fermé en mode paie. */
  utilisateursVisibles: boolean;
  /** La carte « Statut CSE » n'existe que si la société doit avoir un CSE. */
  cseVisible: boolean;
}

export interface ResultatDeRecherche extends EntreeDeLIndex {
  /** Pourquoi la carte ne peut pas s'ouvrir ici, ou `null`. */
  indisponible: string | null;
}

function raisonIndisponible(carte: CarteDeReglages, contexte: ContexteDeRecherche): string | null {
  if (carte.onglet === "utilisateurs" && !contexte.utilisateursVisibles) {
    return "Cet onglet n'apparaît pas en mode paie.";
  }
  if (carte.section === "dialogue-social" && !contexte.cseVisible) {
    return "Cette carte n'apparaît pas : d'après l'effectif, la société n'a pas à avoir de CSE.";
  }
  return null;
}

/** Toutes les entrées qui portent tous les mots, la meilleure d'abord. */
export function chercherReglages(
  requete: string,
  contexte: ContexteDeRecherche,
): ResultatDeRecherche[] {
  const mots = motsDeLaRequete(requete);
  if (mots.length === 0) return [];
  // À égalité, la case qui se modifie avant le tableau qui la rappelle.
  const rappel = (entree: EntreeDeLIndex) => Number(Boolean(entree.carte.lectureSeule));
  return ENTREES_EN_MOTS.map(({ entree, champs }, rang) => {
    const points = mots.map((mot) => pointsDuMot(mot, champs));
    const total = points.some((p) => p === 0) ? 0 : points.reduce((somme, p) => somme + p, 0);
    return { entree, total, rang };
  })
    .filter(({ total }) => total > 0)
    .sort((a, b) => b.total - a.total || rappel(a.entree) - rappel(b.entree) || a.rang - b.rang)
    .map(({ entree }) => ({
      ...entree,
      indisponible: raisonIndisponible(entree.carte, contexte),
    }));
}
