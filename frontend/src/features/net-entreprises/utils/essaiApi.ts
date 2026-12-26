// Aides de la carte « Essai de l'API net-entreprises » (environnement de test).

/** Mois déclaré par défaut : le mois précédent, au format AAAA-MM. */
export function moisParDefaut(aujourdhui: Date = new Date()): string {
  const annee = aujourdhui.getMonth() === 0 ? aujourdhui.getFullYear() - 1 : aujourdhui.getFullYear();
  const mois = aujourdhui.getMonth() === 0 ? 12 : aujourdhui.getMonth();
  return `${annee}-${String(mois).padStart(2, "0")}`;
}

/** Statut d'un retour (guide de l'API DSN § 3.4.4) en mots simples. */
export function libelleStatutRetour(statut: string): string {
  switch ((statut || "").trim().toUpperCase()) {
    case "OK":
      return "Accepté";
    case "KO":
      return "Refusé";
    case "ANO":
      return "Accepté avec anomalies";
    case "EN COURS":
      return "En cours";
    default:
      return statut || "—";
  }
}

/** « 20261226180000 » → « 26/12/2026 18:00 » ; autre valeur rendue telle quelle. */
export function dateDeLApi(valeur: string | null | undefined): string {
  if (!valeur) return "—";
  const m = /^(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})/.exec(valeur);
  if (!m) return valeur;
  return `${m[3]}/${m[2]}/${m[1]} ${m[4]}:${m[5]}`;
}
