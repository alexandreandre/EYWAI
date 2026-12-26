import { describe, expect, it } from "vitest";
import { dateDeLApi, libelleStatutRetour, moisParDefaut } from "./essaiApi";

describe("essai de l'API net-entreprises", () => {
  it("propose le mois précédent, janvier compris", () => {
    expect(moisParDefaut(new Date(2026, 11, 26))).toBe("2026-11");
    expect(moisParDefaut(new Date(2027, 0, 3))).toBe("2026-12");
  });

  it("dit le statut d'un retour en mots simples", () => {
    expect(libelleStatutRetour("OK")).toBe("Accepté");
    expect(libelleStatutRetour("KO")).toBe("Refusé");
    expect(libelleStatutRetour("ANO")).toBe("Accepté avec anomalies");
    expect(libelleStatutRetour("en cours")).toBe("En cours");
    expect(libelleStatutRetour("")).toBe("—");
  });

  it("lit les dates de l'API", () => {
    expect(dateDeLApi("20261226180512")).toBe("26/12/2026 18:05");
    expect(dateDeLApi(null)).toBe("—");
    expect(dateDeLApi("demain")).toBe("demain");
  });
});
