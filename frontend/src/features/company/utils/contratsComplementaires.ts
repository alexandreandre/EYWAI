import type { ContratComplementaire } from '@/api/dsnParametrage';

/**
 * Contrats complémentaires de l'écran (lot OC, 26/12/2026) : un contrat connu (même
 * référence et même organisme) garde son ordre ; un contrat de la fiche qui manque prend
 * le premier ordre libre. Même règle que le serveur (`contrats_complementaires.py`).
 */
function ordresPris(contrats: ContratComplementaire[]): Set<number> {
  const pris = new Set<number>();
  for (const c of contrats) {
    const n = Number.parseInt(String(c.ordre ?? ''), 10);
    if (Number.isFinite(n)) pris.add(n);
  }
  return pris;
}

function code(v: unknown): string {
  return String(v ?? '').replace(/\s+/g, '').toUpperCase();
}

export function ajouterLesContratsDeLaFiche(
  existants: ContratComplementaire[],
  proposes: ContratComplementaire[],
): { contrats: ContratComplementaire[]; ajoutes: number } {
  const resultat = existants.map((c) => ({ ...c }));
  const pris = ordresPris(resultat);
  let ajoutes = 0;
  for (const p of proposes) {
    const reference = code(p.reference);
    if (!reference) continue;
    const organisme = code(p.organisme);
    const connu = resultat.find(
      (c) => code(c.reference) === reference && (!code(c.organisme) || !organisme || code(c.organisme) === organisme),
    );
    if (connu) {
      if (!connu.libelle && p.libelle) connu.libelle = p.libelle;
      if (!connu.delegataire && p.delegataire) connu.delegataire = p.delegataire;
      continue;
    }
    let suivant = 1;
    while (pris.has(suivant)) suivant += 1;
    pris.add(suivant);
    resultat.push({
      reference,
      organisme,
      delegataire: code(p.delegataire),
      nature: '01',
      ordre: String(suivant),
      libelle: p.libelle ?? '',
    });
    ajoutes += 1;
  }
  return { contrats: resultat, ajoutes };
}

/** Deux contrats avec le même ordre : les blocs des salariés ne sauraient pas lequel viser. */
export function ordresEnDouble(contrats: ContratComplementaire[]): string[] {
  const vus = new Map<string, number>();
  for (const c of contrats) {
    const o = String(c.ordre ?? '').trim();
    if (o) vus.set(o, (vus.get(o) ?? 0) + 1);
  }
  return [...vus.entries()].filter(([, n]) => n > 1).map(([o]) => o);
}

/** « 4.715 % », « 62.32 € » : ce que la ligne de la fiche fait payer. */
export function tauxOuMontant(ligne: { taux: string; montant: string }): string {
  if (ligne.taux) return `${ligne.taux.replace('.', ',')} %`;
  if (ligne.montant) return `${ligne.montant.replace('.', ',')} €`;
  return '—';
}
