import { defineConfig, devices } from '@playwright/test';
import { BASE_URL, etatAuth, identifiantsPresents } from './e2e/helpers/env';

/**
 * Config E2E MARTINE — cible par défaut : l'ENVIRONNEMENT DE TEST (Cloud Run).
 *
 * Identifiants et surcharges dans frontend/.env.e2e (gitignoré, voir
 * .env.e2e.example). La garde anti-prod (allowlist d'hôtes) vit dans
 * e2e/helpers/env.ts et s'applique dès le chargement de ce fichier.
 */

if (!identifiantsPresents) {
  console.warn(
    '[e2e] E2E_QA_EMAIL / E2E_QA_PASSWORD absents : seuls les tests publics tourneront. ' +
      'Renseigne frontend/.env.e2e (voir docs/reference/strategie-qa.md).',
  );
}

export default defineConfig({
  testDir: './e2e',
  outputDir: './test-results',
  // Deux fichiers à la fois, jamais plus : la base de test est petite et de vraies
  // personnes y travaillent. Un seul ouvrier prenait 23 minutes (116 tests, 01/01).
  fullyParallel: false,
  workers: 2,
  // Une reprise, pas deux : un test cassé pour de bon coûtait trois fois son
  // délai, et cinq d'entre eux faisaient dépasser les 30 minutes du job.
  retries: 1,
  // La suite s'arrête d'elle-même avant que GitHub ne coupe le job à 30 minutes :
  // elle finit rouge, avec la liste des échecs et des tests non joués, au lieu
  // d'« annulée » sans résultat. Pareil quand tout casse à la fois.
  globalTimeout: process.env.CI ? 25 * 60_000 : 0,
  maxFailures: process.env.CI ? 15 : 0,
  timeout: 90_000,
  expect: { timeout: 15_000 },
  // « list » : chaque test, son résultat et sa durée, lisibles dans le journal.
  reporter: process.env.CI ? [['list'], ['github']] : [['list'], ['html', { open: 'never' }]],
  use: {
    baseURL: BASE_URL,
    locale: 'fr-FR',
    timezoneId: 'Europe/Paris',
    navigationTimeout: 45_000,
    actionTimeout: 20_000,
    // PLAYWRIGHT_NO_MEDIA (CI, dépôt public) : aucune capture — les données
    // affichées sont réelles et ne doivent jamais finir dans un artefact.
    trace: process.env.PLAYWRIGHT_NO_MEDIA ? 'off' : 'retain-on-failure',
    screenshot: process.env.PLAYWRIGHT_NO_MEDIA ? 'off' : 'only-on-failure',
    video: process.env.PLAYWRIGHT_NO_MEDIA ? 'off' : 'retain-on-failure',
  },
  projects: [
    {
      name: 'public',
      testMatch: /public\/.*\.spec\.ts/,
      use: { ...devices['Desktop Chrome'] },
    },
    ...(identifiantsPresents
      ? [
          {
            name: 'setup',
            testMatch: /auth\.setup\.ts/,
            use: { ...devices['Desktop Chrome'] },
          },
          {
            name: 'connecte',
            testMatch: /connecte\/.*\.spec\.ts/,
            dependencies: ['setup'],
            use: { ...devices['Desktop Chrome'], storageState: etatAuth(0) },
          },
        ]
      : []),
  ],
});
