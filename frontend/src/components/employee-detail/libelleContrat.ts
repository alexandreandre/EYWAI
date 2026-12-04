/**
 * La ligne du contrat de la fiche dans la carte « Contrats » : « Contrat en cours », ou
 * « Dernier contrat » s'il est fini (04/12/2026 : sous un « CDD » pré-choisi, la carte
 * se lisait « vous êtes en CDD » pour un salarié en CDI).
 */
export function libelleContratEnCours(fin: string | null | undefined, aujourdHui = new Date()): string {
  const finJour = (fin ?? '').slice(0, 10);
  if (!finJour) return 'Contrat en cours';
  const ref = `${aujourdHui.getFullYear()}-${String(aujourdHui.getMonth() + 1).padStart(2, '0')}-${String(aujourdHui.getDate()).padStart(2, '0')}`;
  return finJour < ref ? 'Dernier contrat' : 'Contrat en cours';
}
