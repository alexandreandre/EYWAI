import { describe, expect, it, vi } from 'vitest';

import {
  chercherCommunes,
  codePostalComplet,
  decisionVille,
  etatVille,
  memeVille,
} from './communesCodePostal';

/** API geo.api.gouv.fr simulée : rend `corps` avec le statut voulu. */
function apiSimulee(corps: unknown, ok = true) {
  return vi.fn(async () => ({ ok, json: async () => corps }));
}

describe('codePostalComplet', () => {
  it('ne garde que 5 chiffres', () => {
    expect(codePostalComplet('69001')).toBe('69001');
    expect(codePostalComplet(' 69 001 ')).toBe('69001');
    expect(codePostalComplet('6900')).toBe('');
    expect(codePostalComplet('69A01')).toBe('');
    expect(codePostalComplet(undefined)).toBe('');
  });
});

describe('memeVille', () => {
  it('ignore casse, accents, tirets et espaces', () => {
    expect(memeVille('Saint-Étienne', 'SAINT ETIENNE')).toBe(true);
    expect(memeVille("L'Isle-d'Abeau", 'l isle d abeau')).toBe(true);
    expect(memeVille('Lyon', 'Villeurbanne')).toBe(false);
    expect(memeVille('', '')).toBe(false);
  });
});

describe('chercherCommunes', () => {
  it("n'envoie que le code postal, sans cookie ni page d'origine", async () => {
    const api = apiSimulee([{ nom: 'Lyon', code: '69381' }]);
    await chercherCommunes('69001', { fetchImpl: api });
    expect(api).toHaveBeenCalledTimes(1);
    const [url, init] = api.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe('https://geo.api.gouv.fr/communes?codePostal=69001&fields=nom&format=json');
    expect(init.credentials).toBe('omit');
    expect(init.referrerPolicy).toBe('no-referrer');
  });

  it('rend les communes triées, sans doublon ni nom vide', async () => {
    const api = apiSimulee([{ nom: 'Saint-Denis-lès-Bourg' }, { nom: 'Bourg-en-Bresse' }, { nom: 'Bourg-en-Bresse' }, { nom: '' }, {}]);
    expect(await chercherCommunes('01000', { fetchImpl: api })).toEqual(['Bourg-en-Bresse', 'Saint-Denis-lès-Bourg']);
  });

  it("n'appelle pas l'API sans code postal complet", async () => {
    const api = apiSimulee([]);
    expect(await chercherCommunes('690', { fetchImpl: api })).toEqual([]);
    expect(api).not.toHaveBeenCalled();
  });

  it('lève une erreur si l’API est en panne ou répond mal', async () => {
    await expect(chercherCommunes('69001', { fetchImpl: apiSimulee(null, false) })).rejects.toThrow();
    await expect(chercherCommunes('69001', { fetchImpl: apiSimulee({ erreur: 'x' }) })).rejects.toThrow();
    const reseauCoupe = vi.fn(async () => {
      throw new TypeError('Failed to fetch');
    });
    await expect(chercherCommunes('69001', { fetchImpl: reseauCoupe })).rejects.toThrow();
  });
});

describe('decisionVille', () => {
  const base = { codePostal: '69001', codePostalInitial: '' };

  it("une seule commune : ville remplie d'office", () => {
    expect(decisionVille({ ...base, communes: ['Lyon'], villeActuelle: '' })).toEqual({ type: 'remplir', ville: 'Lyon' });
  });

  it('code postal changé : la ville d’avant est remplacée', () => {
    expect(
      decisionVille({ communes: ['Lyon'], villeActuelle: 'Paris', codePostal: '69001', codePostalInitial: '75001' }),
    ).toEqual({ type: 'remplir', ville: 'Lyon' });
  });

  it('fiche rouverte avec sa ville : on n’y touche pas', () => {
    expect(
      decisionVille({ communes: ['Lyon'], villeActuelle: 'LYON 1ER', codePostal: '69001', codePostalInitial: '69001' }),
    ).toEqual({ type: 'rien' });
  });

  it('ville déjà juste (autre casse) : rien', () => {
    expect(decisionVille({ ...base, communes: ['Lyon'], villeActuelle: 'LYON' })).toEqual({ type: 'rien' });
  });

  it('plusieurs communes : la ville hors liste est vidée pour être choisie', () => {
    const communes = ['Bourg-en-Bresse', 'Saint-Denis-lès-Bourg'];
    expect(decisionVille({ ...base, codePostal: '01000', communes, villeActuelle: 'Lyon' })).toEqual({ type: 'vider' });
    expect(decisionVille({ ...base, codePostal: '01000', communes, villeActuelle: '' })).toEqual({ type: 'rien' });
  });

  it('API muette (aucune commune) : rien', () => {
    expect(decisionVille({ ...base, communes: [], villeActuelle: 'Lyon' })).toEqual({ type: 'rien' });
  });
});

describe('etatVille', () => {
  const base = { codePostal: '01000', enCours: false, enPanne: false, villeActuelle: '', saisieLibre: false };

  it('sans code postal complet : champ libre, sans message', () => {
    expect(etatVille({ ...base, codePostal: '010', communes: undefined })).toMatchObject({ mode: 'libre', message: null });
  });

  it('recherche en cours : le dit', () => {
    expect(etatVille({ ...base, enCours: true, communes: undefined }).message).toMatch(/Recherche des communes/);
  });

  it('API en panne : champ libre et petit texte, jamais muet', () => {
    const etat = etatVille({ ...base, enPanne: true, communes: undefined });
    expect(etat.mode).toBe('libre');
    expect(etat.ton).toBe('alerte');
    expect(etat.message).toMatch(/indisponible.*saisissez la ville/);
  });

  it('API muette : champ libre et petit texte', () => {
    const etat = etatVille({ ...base, communes: [] });
    expect(etat.mode).toBe('libre');
    expect(etat.message).toMatch(/Aucune commune/);
  });

  it('plusieurs communes : liste au choix', () => {
    const etat = etatVille({ ...base, communes: ['Bourg-en-Bresse', 'Saint-Denis-lès-Bourg'] });
    expect(etat.mode).toBe('liste');
    expect(etat.options).toEqual(['Bourg-en-Bresse', 'Saint-Denis-lès-Bourg']);
  });

  it('plusieurs communes : la ville saisie hors liste reste choisissable', () => {
    const etat = etatVille({ ...base, communes: ['Bourg-en-Bresse', 'Saint-Denis-lès-Bourg'], villeActuelle: 'Bourg Cedex' });
    expect(etat.options).toContain('Bourg Cedex');
  });

  it('« Autre ville » : retour au champ libre', () => {
    const etat = etatVille({ ...base, communes: ['Bourg-en-Bresse', 'Saint-Denis-lès-Bourg'], saisieLibre: true });
    expect(etat.mode).toBe('libre');
  });

  it('une seule commune : champ libre rempli, et signale une ville différente', () => {
    expect(etatVille({ ...base, codePostal: '69001', communes: ['Lyon'], villeActuelle: 'Lyon' }).message).toMatch(
      /trouvée/,
    );
    const autre = etatVille({ ...base, codePostal: '69001', communes: ['Lyon'], villeActuelle: 'Paris' });
    expect(autre.mode).toBe('libre');
    expect(autre.message).toMatch(/Lyon/);
  });
});
