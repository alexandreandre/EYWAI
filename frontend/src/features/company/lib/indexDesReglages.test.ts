import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

import {
  CARTES_DE_REGLAGES,
  ENTREES_DE_L_INDEX,
  TITRES_SECTIONS,
  TITRES_SOUS_SECTIONS,
  chercherReglages,
  cheminDeLaCarte,
  normaliser,
} from "./indexDesReglages";

const SRC = path.resolve(__dirname, "../../..");
const lire = (fichier: string) => readFileSync(path.join(SRC, fichier), "utf-8");
const ONGLET_PAIE = lire("features/company/components/CompanyPayrollTab.tsx");

/** Le code d'un écran, tel qu'il se lit : entités, apostrophes et retours à la ligne effacés. */
const texteDuCode = (code: string) =>
  code
    .replace(/\{\s*['"] ['"]\s*\}/g, " ")
    .replace(/&apos;|&rsquo;|\\'|’/g, "'")
    .replace(/&nbsp;|\u00a0|\u202f/g, " ")
    .replace(/&amp;/g, "&")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/\s+/g, " ");

/** Le libellé est un texte entier (entre balises ou guillemets), pas un bout de mot. */
const estUnTexteEntier = (code: string, libelle: string) => {
  const exact = texteDuCode(libelle).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return new RegExp(`[>"'\`}] ?${exact} ?[<"'\`{]`).test(code);
};

const TOUT_VISIBLE = { utilisateursVisibles: true, cseVisible: true };
const libelles = (requete: string) =>
  chercherReglages(requete, TOUT_VISIBLE).map((r) => r.libelle);

describe("index des réglages : fidèle à l'écran", () => {
  it.each(CARTES_DE_REGLAGES.map((carte) => [carte.id, carte] as const))(
    "%s : titre et libellés existent dans le code de la carte",
    (_id, carte) => {
      const code = carte.fichiers.map((f) => texteDuCode(lire(f))).join(" ");
      const fenetres = carte.reglages.flatMap((r) => r.groupe?.match(/« (.+) »/)?.[1] ?? []);
      const absents = [carte.titre, ...fenetres, ...carte.reglages.map((r) => r.libelle)].filter(
        (libelle) => !estUnTexteEntier(code, libelle),
      );
      expect(absents).toEqual([]);
    },
  );

  it("chaque carte de l'onglet Paramètres paie a son repère et son entrée", () => {
    const importees = [...ONGLET_PAIE.matchAll(/^import (?:\{ )?(\w+)(?: \})? from "@\/([^"]+)";$/gm)]
      .filter(([, nom]) => ONGLET_PAIE.includes(`<${nom}`))
      .filter(([, , chemin]) => /(^components\/Coll|^features\/)/.test(chemin))
      .map(([, , chemin]) => `${chemin}.tsx`)
      .filter((f) => !/HubIntro|PayrollSettingsSection|RepereCarte/.test(f));
    expect(importees.length).toBeGreaterThan(30);

    const indexes = new Set(CARTES_DE_REGLAGES.flatMap((c) => c.fichiers));
    expect(importees.filter((f) => !indexes.has(f))).toEqual([]);

    const reperes = [...ONGLET_PAIE.matchAll(/<RepereCarte id="([^"]+)"/g)].map(([, id]) => id);
    const attendus = CARTES_DE_REGLAGES.filter((c) => c.onglet === "paie").map((c) => c.id);
    expect([...reperes].sort()).toEqual([...attendus].sort());
  });

  it("chaque repère est dans la section et la sous-section de l'index", () => {
    for (const carte of CARTES_DE_REGLAGES.filter((c) => c.onglet === "paie")) {
      const avant = ONGLET_PAIE.slice(0, ONGLET_PAIE.indexOf(`<RepereCarte id="${carte.id}"`));
      const section = [...avant.matchAll(/renderSection\(\s*"([^"]+)"/g)].pop()?.[1];
      expect([carte.id, section]).toEqual([carte.id, carte.section]);
      const sousSection =
        section === "temps-travail"
          ? [...avant.matchAll(/renderSousSection\(\s*"([^"]+)"/g)].pop()?.[1]
          : undefined;
      expect([carte.id, sousSection]).toEqual([carte.id, carte.sousSection]);
    }
  });

  it("les titres de section sont ceux de l'écran", () => {
    const code = texteDuCode(ONGLET_PAIE);
    for (const titre of [...Object.values(TITRES_SECTIONS), ...Object.values(TITRES_SOUS_SECTIONS)]) {
      expect(code).toContain(`"${titre}"`);
    }
  });

  it("chaque carte des autres onglets a son repère", () => {
    const code = [
      "pages/rh/CompanyPage.tsx",
      "features/company/components/MutuelleManagementTab.tsx",
    ]
      .map(lire)
      .join("\n");
    const ailleurs = CARTES_DE_REGLAGES.filter((c) => c.onglet !== "paie").map((c) => c.id);
    expect(ailleurs.filter((id) => !code.includes(`<RepereCarte id="${id}"`))).toEqual([]);
  });

  it("ids uniques, une phrase finie partout, « Martine » et rien d'autre", () => {
    const ids = CARTES_DE_REGLAGES.map((c) => c.id);
    expect(new Set(ids).size).toBe(ids.length);
    for (const e of ENTREES_DE_L_INDEX) {
      for (const phrase of [e.fait, e.effet, e.defaut, e.quand]) {
        if (phrase !== undefined) expect(phrase.trim()).toMatch(/[.!?]$/);
      }
    }
    expect(JSON.stringify(CARTES_DE_REGLAGES)).not.toMatch(/eywai/i);
  });
});

describe("recherche d'un réglage", () => {
  it("ne tient compte ni des accents, ni de la casse, ni du pluriel", () => {
    expect(normaliser("L’Arrêté  des Variables")).toBe("l arrete des variables");
    expect(libelles("CONGES PAYES")).toContain("Valorisation des congés payés");
    expect(libelles("congé payé")).toEqual(libelles("congés payés"));
  });

  it.each([
    ["taux at", "Taux AT/MP (%)"],
    ["accident du travail", "Taux AT/MP (%)"],
    ["dixième", "Valorisation des congés payés"],
    ["mutuelle montant", "Montant salarial (€) *"],
    ["iban urssaf", "IBAN du compte prélevé"],
    ["déclarant", "Contacts de la déclaration"],
    ["panier", "Éligible panier repas"],
    ["subrogation", "Mode de subrogation"],
    ["carence", "Délai de carence employeur (jours)"],
    ["signataire", "Nom du signataire"],
    ["pentecôte", "Journée de solidarité (date de l'année en cours)"],
    ["14 heures", "Les premières heures du mois au compteur, le reste payé"],
    ["rtt", "Mode RTT annuel"],
  ])("« %s » donne « %s » dans les premiers", (requete, attendu) => {
    expect(libelles(requete).slice(0, 8)).toContain(attendu);
  });

  it("à égalité, la case qui se modifie passe avant son rappel", () => {
    expect(libelles("taux AT").slice(0, 2)).toEqual(["Taux AT/MP (%)", "Taux Accident Travail (AT/MP)"]);
  });

  it("tous les mots doivent y être, et rien ne sort pour rien", () => {
    expect(chercherReglages("zzz", TOUT_VISIBLE)).toEqual([]);
    expect(chercherReglages("   ", TOUT_VISIBLE)).toEqual([]);
    expect(chercherReglages("panier zzz", TOUT_VISIBLE)).toEqual([]);
  });

  it("dit pourquoi une carte ne peut pas s'ouvrir", () => {
    const [cse] = chercherReglages("comité social", { utilisateursVisibles: false, cseVisible: false });
    expect(cse.carte.id).toBe("cse");
    expect(cse.indisponible).toMatch(/pas à avoir de CSE/);
    const [acces] = chercherReglages("accès applicatif", { utilisateursVisibles: false, cseVisible: true });
    expect(acces.indisponible).toMatch(/mode paie/);
    expect(chercherReglages("accès applicatif", TOUT_VISIBLE)[0].indisponible).toBeNull();
  });

  it("le chemin ne répète pas deux fois la même étape", () => {
    for (const carte of CARTES_DE_REGLAGES) {
      const chemin = cheminDeLaCarte(carte);
      expect(chemin.filter((e, i) => e === chemin[i - 1])).toEqual([]);
    }
  });
});
