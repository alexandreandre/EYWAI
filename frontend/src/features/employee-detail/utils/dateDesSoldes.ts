/**
 * La date des soldes de congés de la fiche (SOLDES-DATE, retour d'Elsa du
 * 03/12, M20). Le serveur les calcule au jour J : jours pris jusqu'à
 * aujourd'hui, acquis jusqu'à la fin du mois en cours. Le bulletin, lui,
 * montre les soldes à la fin de son mois : sans date, la fiche semblait fausse.
 */

const MOIS = [
  'janvier',
  'février',
  'mars',
  'avril',
  'mai',
  'juin',
  'juillet',
  'août',
  'septembre',
  'octobre',
  'novembre',
  'décembre',
];

/** `aujourdhui` au format AAAA-MM-JJ (jour de Paris). */
export function phraseDateDesSoldes(aujourdhui: string): string {
  const [annee, mois, jour] = aujourdhui.slice(0, 10).split('-');
  const nomDuMois = MOIS[Number(mois) - 1];
  const date = annee && mois && jour ? `${jour}/${mois}/${annee}` : aujourdhui;
  const quel = nomDuMois ? ` (${nomDuMois})` : '';
  return `Soldes au ${date}${quel} : acquis jusqu’à la fin du mois, pris jusqu’à aujourd’hui ; le bulletin montre les soldes à la fin de son mois.`;
}
