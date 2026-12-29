import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { createPath, resolvePath } from 'react-router-dom';

import { adresseAvecAncre } from './useSearchParamsAvecAncre';

describe('changer un paramètre garde l’onglet porté par l’ancre', () => {
  it('« Catalogue » reste dans « Formations »', () => {
    const cible = adresseAvecAncre(new URLSearchParams('sub=catalogue'), '#formations');
    expect(createPath(resolvePath(cible, '/formation'))).toBe('/formation?sub=catalogue#formations');
  });

  it('sans paramètre, pas de « ? » en trop', () => {
    expect(adresseAvecAncre(new URLSearchParams(), '#entretiens')).toEqual({ search: '', hash: '#entretiens' });
  });

  it.each([
    'features/formation/components/tabs/FormationsTab.tsx',
    'features/formation/components/tabs/ConformiteTab.tsx',
    'features/formation/components/tabs/DeveloppementTab.tsx',
    'features/formation/components/tabs/ParametresTab.tsx',
    'pages/rh/AnnualReviews.tsx',
  ])('%s n’efface plus l’ancre', (fichier) => {
    const source = readFileSync(`src/${fichier}`, 'utf8');
    expect(source).toContain('useSearchParamsAvecAncre()');
    expect(source).not.toMatch(/\buseSearchParams\(\)/);
  });
});
