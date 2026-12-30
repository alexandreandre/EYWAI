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
// L'API n'est pas lancée : seules les pages publiques s'affichent en entier.
// Pour un écran connecté, partir d'un test qui simule l'API avec page.route()
// (modèles : frontend/e2e/connecte/18-preparation-lyon.spec.ts).
import { spawn } from 'node:child_process';
import { mkdirSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const SITE = join(dirname(fileURLToPath(import.meta.url)), '..', 'frontend');
const PORT = 5199;
const BASE = `http://127.0.0.1:${PORT}`;
const DOSSIER = process.env.CAPTURES_DIR || '/tmp/captures';
const CHROME = process.env.CHROME_PATH || (process.platform === 'linux' ? '/usr/bin/google-chrome' : undefined);

const { chromium } = createRequire(join(SITE, 'package.json'))('@playwright/test');
const pages = process.argv.slice(2);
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
  for (const chemin of pages) {
    const page = await contexte.newPage();
    const erreurs = [];
    page.on('pageerror', (e) => erreurs.push(e.message));
    await page.goto(BASE + chemin, { waitUntil: 'load' });
    await page.waitForTimeout(1500);
    const deborde = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    const fichier = join(DOSSIER, `${chemin.replace(/\W+/g, '-').replace(/^-|-$/g, '') || 'accueil'}.png`);
    await page.screenshot({ path: fichier });
    if (deborde > 0 || erreurs.length > 0) probleme = true;
    console.log(
      `${chemin} → ${fichier} | ${deborde > 0 ? `DÉBORDE de ${deborde} px` : 'largeur ok'} | ${
        erreurs.length ? `erreurs JS : ${erreurs.join(' ; ')}` : 'aucune erreur JS'
      }`,
    );
    await page.close();
  }
} finally {
  await navigateur?.close();
  try {
    process.kill(-serveur.pid);
  } catch {
    // déjà arrêté
  }
}
process.exit(probleme ? 1 : 0);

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
