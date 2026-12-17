#!/usr/bin/env node
// Captures d'écran au format téléphone, sans base ni secret.
//
//   node scripts/captures-telephone.mjs / /login
//
// Lance le site en local, photographie chaque page en 390 × 844, puis arrête le
// serveur. Signale une page qui déborde en largeur et les erreurs JavaScript.
// Les images vont dans /tmp/captures (ou CAPTURES_DIR) : on les montre dans la
// conversation, on ne les commite pas.
//
// Écran connecté : ajouter --profil, qui ouvre une session inventée et simule l'API
// avec scripts/captures/<profil>.json. Aucune requête ne part vers un vrai serveur.
//
//   node scripts/captures-telephone.mjs --profil rh /employees /payroll
//
// Une adresse absente du fichier reçoit la réponse « defaut » et s'affiche dans la
// liste « non simulé » : la compléter avec des données inventées, jamais réelles.
import { spawn } from 'node:child_process';
import { mkdirSync, readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const ICI = dirname(fileURLToPath(import.meta.url));
const SITE = join(ICI, '..', 'frontend');
const PORT = 5199;
const BASE = `http://127.0.0.1:${PORT}`;
const DOSSIER = process.env.CAPTURES_DIR || '/tmp/captures';
const CHROME = process.env.CHROME_PATH || (process.platform === 'linux' ? '/usr/bin/google-chrome' : undefined);

const { chromium } = createRequire(join(SITE, 'package.json'))('@playwright/test');
const pages = process.argv.slice(2);
let profil = null;
const option = pages.indexOf('--profil');
if (option !== -1) {
  const [, nom] = pages.splice(option, 2);
  profil = JSON.parse(readFileSync(join(ICI, 'captures', `${nom}.json`), 'utf8'));
}
const nonSimule = new Set();
if (pages.length === 0) pages.push('/');
mkdirSync(DOSSIER, { recursive: true });

const serveur = spawn('npx', ['vite', '--port', String(PORT), '--strictPort', '--host', '127.0.0.1'], {
  cwd: SITE,
  stdio: 'ignore',
  detached: true,
});
let navigateur;
let probleme = false;
try {
  await attendreLeSite();
  navigateur = await chromium.launch({ executablePath: CHROME });
  const contexte = await navigateur.newContext({
    viewport: { width: 390, height: 844 },
    deviceScaleFactor: 2,
    isMobile: true,
    hasTouch: true,
    locale: 'fr-FR',
  });
  if (profil) await simuler(contexte);
  for (const chemin of pages) {
    const page = await contexte.newPage();
    const erreurs = [];
    page.on('pageerror', (e) => erreurs.push(e.message));
    await page.goto(BASE + chemin, { waitUntil: 'load' });
    const charge = await pageChargee(page);
    const deborde = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    const fichier = join(DOSSIER, `${chemin.replace(/\W+/g, '-').replace(/^-|-$/g, '') || 'accueil'}.png`);
    await page.screenshot({ path: fichier });
    if (!charge || deborde > 0 || erreurs.length > 0) probleme = true;
    console.log(
      `${chemin} → ${fichier} | ${charge ? '' : 'RESTE EN CHARGEMENT | '}${deborde > 0 ? `DÉBORDE de ${deborde} px` : 'largeur ok'} | ${
        erreurs.length ? `erreurs JS : ${erreurs.join(' ; ')}` : 'aucune erreur JS'
      }`,
    );
    await page.close();
  }
  if (nonSimule.size > 0) console.log(`non simulé (réponse par défaut) : ${[...nonSimule].sort().join(', ')}`);
} finally {
  await navigateur?.close();
  try {
    process.kill(-serveur.pid);
  } catch {
    // déjà arrêté
  }
}
process.exit(probleme ? 1 : 0);

// En local, la première visite compile la page : attendre la fin du réseau, puis
// la disparition du texte et des squelettes de chargement.
async function pageChargee(page) {
  await page.waitForLoadState('networkidle', { timeout: 20_000 }).catch(() => {});
  const fini = await page
    .waitForFunction(
      () => !/chargement/i.test(document.body.innerText) && !document.querySelector('.animate-pulse, .animate-spin'),
      null,
      { timeout: 10_000 },
    )
    .then(() => true, () => false);
  await page.waitForTimeout(600);
  return fini;
}

async function attendreLeSite() {
  for (let i = 0; i < 60; i += 1) {
    if (serveur.exitCode !== null) throw new Error(`Le site ne démarre pas (port ${PORT} déjà pris ?).`);
    try {
      if ((await fetch(BASE)).ok) return;
    } catch {
      // pas encore prêt
    }
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error('Le site ne répond pas après 30 secondes.');
}

async function simuler(contexte) {
  await contexte.addInitScript((stock) => {
    for (const [cle, valeur] of Object.entries(stock)) {
      localStorage.setItem(cle, typeof valeur === 'string' ? valeur : JSON.stringify(valeur));
    }
  }, profil.localStorage ?? {});
  await contexte.route(
    (url) => url.pathname.startsWith('/api/'),
    async (route) => {
      const requete = route.request();
      const { pathname } = new URL(requete.url());
      if (requete.method() !== 'GET') return route.fulfill({ status: 409, json: { error: 'Écriture simulée' } });
      if (!(pathname in profil.api)) nonSimule.add(pathname);
      return route.fulfill({ json: profil.api[pathname] ?? profil.defaut });
    },
  );
}
