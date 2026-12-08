import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

/**
 * Équipe RH, 02/12 : « Récupération (compteur) » cherchée dans le calendrier
 * commun. La fiche salarié, le tiroir et la saisie d'un jour de la vue
 * Planning passent par le même crochet (même pose, même garde) ; l'aide
 * commune dit où la trouver et quand elle n'existe pas.
 */
const SRC = path.resolve(__dirname, "..");
const lire = (rel: string) => readFileSync(path.join(SRC, rel), "utf8").replace(/\s+/g, " ");

describe("Récupération au calendrier : un seul crochet pour les trois écrans", () => {
  const fiche = lire("features/employee-detail/components/EmployeeDetailCalendarTab.tsx");
  const tiroir = lire("components/schedules/EmployeeCalendarPanel.tsx");
  const planning = lire("components/schedules/TeamPlanningView.tsx");

  it("la fiche salarié n'a plus sa propre garde : le choix ne disparaît plus quand le calendrier n'est pas enregistré", () => {
    expect(fiche).toContain("useRecuperationAuCalendrier({");
    expect(fiche).toContain("calendrierNonEnregistre: isDirty");
    expect(fiche).toContain("onPoserRecup={recup.proposee ? (jour) => recup.poser([jour]) : undefined}");
    expect(fiche).toContain("poserRecupIndisponible={recup.indisponible}");
    expect(fiche).toContain("<AbsenceRequestModal {...recup.modale} />");
    expect(fiche).toContain("indisponible={recup.indisponiblePour(selectedDays)}");
    expect(fiche).not.toContain("compteurRecup && !isForfaitJour && !isDirty");
    expect(fiche).not.toContain('typeInitial="recuperation_modulation"');
  });

  it("le tiroir du calendrier commun pose la récupération comme la fiche", () => {
    expect(tiroir).toContain("useRecuperationAuCalendrier({");
    expect(tiroir).toContain("calendrierNonEnregistre: isDirty");
    expect(tiroir).toContain("joursRecup={recup.joursRecup}");
    expect(tiroir).toContain("poserRecupIndisponible={recup.indisponible}");
    expect(tiroir).toContain("<BoutonPoserRecuperation");
    expect(tiroir).toContain("indisponible={recup.indisponiblePour(selectedDays)}");
    expect(tiroir).toContain("<AbsenceRequestModal {...recup.modale} />");
  });

  it("la vue Planning lit le compteur du salarié du jour ouvert et garde la fenêtre hors du popover", () => {
    expect(planning).toContain("useRecuperationAuCalendrier({ employeeId: ligneOuverte?.employee.id");
    expect(planning).toContain("isForfaitJour: ligneOuverte?.isForfaitJour ?? false");
    expect(planning).toContain("calendrierIllisible: Boolean(ligneOuverte?.loadError)");
    // Jour déjà pris, absences en cours de lecture : grisé avec la raison du crochet.
    expect(planning).toContain("indisponible: recup.indisponiblePour([day])");
    expect(planning).toContain("recup.poser([day]); setOpenEditor(null);");
    expect(planning).toContain("<AbsenceRequestModal {...recup.modale} />");
    // Le crochet est appelé avant les retours anticipés (chargement, liste vide).
    expect(planning.indexOf("useRecuperationAuCalendrier({")).toBeLessThan(planning.indexOf("if (isLoading) {"));
  });

  it("une seule pose : aucun écran ne fabrique sa propre fenêtre de récupération", () => {
    for (const ecran of [fiche, tiroir, planning]) {
      expect(ecran).not.toContain("recuperation_modulation");
    }
  });
});

describe("La fenêtre dit les jours retirés de la sélection", () => {
  const modal = lire("components/AbsenceRequestModal.tsx");

  it("la remarque passée par le crochet s'affiche sous les jours", () => {
    expect(modal).toContain("remarqueJoursInitiaux = null,");
    expect(modal).toContain("{!isSaisiePeriode && remarqueJoursInitiaux && (");
    expect(modal).toContain('data-testid="jours-deja-pris-retires"');
  });
});

describe("L'aide commune reste vraie", () => {
  const aide = lire("components/schedules/CalendarEntryHelp.tsx");
  const cellule = lire("components/CalendarDayCell.tsx");
  const bouton = lire("components/schedules/BoutonPoserRecuperation.tsx");
  const editeur = lire("components/schedules/PlanningDayEditor.tsx");

  it("chaque nom cité par l'aide est celui de l'écran", () => {
    expect(aide).toContain("« Récupération (compteur)… »");
    expect(cellule).toContain("Récupération (compteur)…");
    expect(aide).toContain("« Poser une récupération »");
    expect(bouton).toContain("Poser une récupération");
    expect(aide).toContain("« Récup. (compteur) »");
    expect(editeur).toContain("<span>Récup. (compteur)</span>");
  });

  it("l'aide dit quand le choix manque ou est grisé", () => {
    expect(aide).toContain("n’existent que si la société tient un compteur de récupération");
    expect(aide).toContain("restent grisés tant que le calendrier n’est pas enregistré");
  });

  it("« Repos / récupération externe » reste retiré (30/11)", () => {
    for (const ecran of [aide, cellule, editeur]) {
      expect(ecran).not.toMatch(/récupération externe/i);
    }
  });
});

describe("Récupération en heures (08/12) : visible au calendrier", () => {
  it("compte les heures validées du mois, jour par jour", async () => {
    const { heuresDeRecuperationDuMois } = await import("@/hooks/useRecuperationAuCalendrier");
    const absence = (over: object) =>
      ({ type: "recuperation_modulation", status: "validated", selected_days: ["2026-11-20"], ...over }) as never;
    expect(
      heuresDeRecuperationDuMois(
        [
          absence({ heures_par_jour: { "2026-11-20": 2 } }),
          absence({ heures_par_jour: { "2026-11-20": 1, "2026-12-01": 4 } }),
          absence({ heures_par_jour: { "2026-11-24": 3 }, status: "cancelled" }),
          absence({ heures_par_jour: null }),
        ],
        2026,
        11,
      ),
    ).toEqual({ 20: 3 });
  });
});
