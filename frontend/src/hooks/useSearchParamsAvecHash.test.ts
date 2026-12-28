import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

import { adresseAvecHash } from './useSearchParamsAvecHash';

describe('changer de sous-onglet garde l’onglet (retour d’Elsa du 28/12)', () => {
  it('le hash reste dans l’adresse', () => {
    const lieu = { pathname: '/formation', hash: '#formations' };
    expect(adresseAvecHash(lieu, new URLSearchParams({ sub: 'catalogue' }))).toEqual({
      pathname: '/formation',
      search: '?sub=catalogue',
      hash: '#formations',
    });
    expect(adresseAvecHash(lieu, new URLSearchParams())).toMatchObject({ search: '', hash: '#formations' });
  });

  it('aucun onglet de Formation n’utilise le setSearchParams qui efface le hash', () => {
    const dossier = join(process.cwd(), 'src/features/formation/components/tabs');
    const fichiers = readdirSync(dossier).map((f) => join(dossier, f));
    fichiers.push(join(process.cwd(), 'src/pages/rh/AnnualReviews.tsx'));
    for (const f of fichiers) {
      expect(readFileSync(f, 'utf8'), f).not.toMatch(/useSearchParams\(\)/);
    }
  });
});
