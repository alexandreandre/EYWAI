import { describe, expect, it } from "vitest";

import { choixDeLaQuestion, estTrameVierge, trameEnTexte } from "./trameEntretien";

const question = (label: string, question_type: string, position = 0, options?: unknown) => ({
  label,
  question_type,
  position,
  options,
});

const trame = {
  sections: [
    {
      title: "Compétences (A = atteint)",
      position: 1,
      questions: [
        question("Initiative", "single_select", 1, ["A", "B", "C"]),
        question("Autonomie", "single_select", 0, ["A", "B", "C"]),
      ],
    },
    {
      title: "Missions du poste",
      position: 0,
      questions: [question("Missions du poste", "textarea")],
    },
    {
      title: "Suite",
      position: 2,
      questions: [
        question("Service", "text", 0),
        question("Même poste ?", "boolean", 1),
        question("Quels ont été vos points forts ?", "textarea", 2),
      ],
    },
  ],
};

describe("trameEnTexte", () => {
  it("écrit les rubriques et les questions dans l'ordre du modèle", () => {
    expect(trameEnTexte(trame)).toBe(
      [
        "1. MISSIONS DU POSTE",
        "",
        "",
        "",
        "",
        "2. COMPÉTENCES (A = atteint)",
        "",
        "Autonomie",
        "Réponse (A / B / C) : ",
        "Commentaires : ",
        "",
        "Initiative",
        "Réponse (A / B / C) : ",
        "Commentaires : ",
        "",
        "",
        "3. SUITE",
        "",
        "Service : ",
        "",
        "Même poste ?",
        "Réponse (Oui / Non) : ",
        "",
        "Quels ont été vos points forts ?",
        "",
      ].join("\n")
    );
  });
});

describe("choixDeLaQuestion", () => {
  it("ne plante pas sur un choix sans liste", () => {
    expect(choixDeLaQuestion({ question_type: "single_select", options: null })).toEqual([]);
  });
});

describe("estTrameVierge", () => {
  const texte = trameEnTexte(trame);
  it("reconnaît une trame à laquelle personne n'a répondu", () => {
    expect(estTrameVierge(`${texte}\n`, texte)).toBe(true);
    expect(estTrameVierge("", texte)).toBe(false);
  });
  it("garde une trame dès la première réponse", () => {
    expect(estTrameVierge(texte.replace("Service : ", "Service : atelier"), texte)).toBe(false);
  });
  it("sans modèle, un texte est toujours un compte-rendu", () => {
    expect(estTrameVierge("", null)).toBe(false);
  });
});
