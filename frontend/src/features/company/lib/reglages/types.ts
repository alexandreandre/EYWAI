// Forme de l'index des réglages (page société) : une carte de l'écran, ses cases.
// Lu par la recherche de la page et par le PDF « case par case ».

import type { PayrollSectionKey } from "@/features/company/components/PayrollSettingsSection";
import type { CompanyPageTab } from "@/features/company/lib/companyPageTabs";

export type OngletDeReglages = Exclude<CompanyPageTab, "indicateurs">;

export type SousSection = "feries-conges" | "organisation" | "pointages";

export interface Reglage {
  /** Libellé exact à l'écran. */
  libelle: string;
  /** Intertitre, onglet ou fenêtre de la carte où se trouve la case. */
  groupe?: string;
  /** Ce que la case fait. */
  fait: string;
  /** Ce que ça change sur le bulletin, la DSN ou les documents. */
  effet: string;
  /** Valeur quand personne n'a rien réglé. */
  defaut?: string;
  /** Quand y toucher. */
  quand?: string;
  /** Mots que la gestionnaire taperait et que l'écran n'emploie pas. */
  motsCles?: string[];
}

export interface CarteDeReglages {
  /** Repère posé sur la carte (`data-carte`), unique. */
  id: string;
  onglet: OngletDeReglages;
  section?: PayrollSectionKey;
  sousSection?: SousSection;
  /** Titre exact à l'écran. */
  titre: string;
  /** Fichiers où se trouvent les libellés, sous `frontend/src/`. Le premier est la carte. */
  fichiers: string[];
  /** À quoi sert la carte, en une ou deux phrases. */
  role: string;
  /** Carte qui montre sans rien régler. */
  lectureSeule?: boolean;
  reglages: Reglage[];
}
