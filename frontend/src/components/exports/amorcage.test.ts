import { describe, expect, it } from "vitest";

import { moisEnCours } from "./amorcage";

describe("moisEnCours", () => {
  it("rend le mois du jour, en janvier et en décembre compris", () => {
    expect(moisEnCours(new Date(2027, 0, 1))).toBe("2027-01");
    expect(moisEnCours(new Date(2026, 11, 31))).toBe("2026-12");
  });
});
