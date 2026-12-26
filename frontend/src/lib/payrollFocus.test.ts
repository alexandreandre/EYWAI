import { describe, expect, it, vi } from 'vitest';

import {
  PAYROLL_FOCUS_NAV_URLS,
  isPayrollFocusActive,
  isPayrollFocusAllowed,
  modePaieCoupeSurCeSite,
  messageHorsModePaie,
  restrictToPayrollFocus,
  etatHorsModePaie,
} from './payrollFocus';

describe('PAYROLL_FOCUS_NAV_URLS', () => {
  it('contient exactement 20 entrées, sans doublon', () => {
    expect(PAYROLL_FOCUS_NAV_URLS).toHaveLength(20);
    expect(new Set(PAYROLL_FOCUS_NAV_URLS).size).toBe(20);
  });

  it('ouvre le Suivi IJSS, où renvoie l’alerte d’un bulletin en arrêt', () => {
    // « IJSS théoriques sur ce bulletin — validez le montant CPAM dans Suivi
    // IJSS avant clôture paie » : la page restait fermée en mode paie (12/10).
    expect(PAYROLL_FOCUS_NAV_URLS).toContain('/suivi-ijss');
    expect(isPayrollFocusAllowed('/suivi-ijss')).toBe(true);
  });

  it('ouvre les augmentations, collectives comprises, à tous les comptes', () => {
    // « Débloquer le module d'augmentation en masse » (experte-comptable, 16/12),
    // « oui, et à tout le monde » (cliente, 23/12).
    expect(PAYROLL_FOCUS_NAV_URLS).toContain('/augmentations-et-promotions');
    expect(isPayrollFocusAllowed('/augmentations-et-promotions')).toBe(true);
  });
});

describe('isPayrollFocusAllowed', () => {
  it('autorise chaque entrée de menu du périmètre', () => {
    for (const url of PAYROLL_FOCUS_NAV_URLS) {
      expect(isPayrollFocusAllowed(url)).toBe(true);
    }
  });

  it('autorise les sous-routes ouvertes depuis ces écrans', () => {
    expect(isPayrollFocusAllowed('/employees/abc-123')).toBe(true);
    expect(isPayrollFocusAllowed('/payroll/abc-123')).toBe(true);
    expect(isPayrollFocusAllowed('/payroll/manuel')).toBe(true);
    expect(isPayrollFocusAllowed('/payslips/abc-123/edit')).toBe(true);
  });

  it('refuse les écrans hors périmètre', () => {
    for (const url of [
      '/cse',
      '/formation',
      '/recruitment',
      '/onboarding',
      '/trial-periods',
      '/teams',
      '/documents',
      '/residence-permits',
      '/medical-follow-up',
      '/annual-reviews',
      '/analytics',
      '/analytics-paie',
      '/analytics-gestion',
      '/users',
      '/planning',
      '/badgeuse-rh',
    ]) {
      expect(isPayrollFocusAllowed(url)).toBe(false);
    }
  });

  it('autorise la page Entreprise, qui porte les réglages de paie', () => {
    // Arrêté de la période de paie, fenêtre des variables corrigée, barèmes
    // de mutuelle : sans elle, le paramétrage d'une société est impossible
    // en mode paie (retour Alexandre 11/09).
    expect(isPayrollFocusAllowed('/company')).toBe(true);
    expect(isPayrollFocusAllowed('/company?tab=paie')).toBe(true);
    expect(PAYROLL_FOCUS_NAV_URLS).toContain('/company');
  });

  it('autorise le Support, lien du pied de la barre latérale', () => {
    // Le lien s'affichait en mode paie mais renvoyait au tableau de bord :
    // la gestionnaire ne pouvait pas ouvrir de ticket.
    expect(isPayrollFocusAllowed('/support')).toBe(true);
    expect(isPayrollFocusAllowed('/support/confirmation')).toBe(true);
    expect(isPayrollFocusAllowed('/support/tickets')).toBe(true);
    expect(isPayrollFocusAllowed('/supports')).toBe(false);
  });

  it('autorise le tableau de bord d’un groupe de sociétés', () => {
    // Entrée construite par la barre latérale pour les gestionnaires
    // multi-sociétés ; elle ramenait au tableau de bord (retour Alexandre 11/09).
    expect(isPayrollFocusAllowed('/groups/1b2c3d')).toBe(true);
    expect(isPayrollFocusAllowed('/groups')).toBe(true);
    expect(PAYROLL_FOCUS_NAV_URLS).not.toContain('/groups');
  });

  it('ignore la query string et le fragment', () => {
    expect(isPayrollFocusAllowed('/employees?alert=deadlines')).toBe(true);
    expect(isPayrollFocusAllowed('/annual-reviews?focus=upcoming')).toBe(false);
    expect(isPayrollFocusAllowed('/formation#entretiens')).toBe(false);
  });

  it('tolère la barre oblique finale', () => {
    expect(isPayrollFocusAllowed('/exports/')).toBe(true);
    expect(isPayrollFocusAllowed('/cse/')).toBe(false);
  });

  it('ne confond pas deux chemins de même préfixe textuel', () => {
    // /employee-exits est désormais DANS le périmètre (parcours STC) : le
    // piège du préfixe se vérifie sur un chemin voisin inexistant.
    expect(isPayrollFocusAllowed('/employee-loans')).toBe(true);
    expect(isPayrollFocusAllowed('/employee-exits')).toBe(true);
    expect(isPayrollFocusAllowed('/employeesXY')).toBe(false);
    expect(isPayrollFocusAllowed('/payrolls')).toBe(false);
  });
});

describe('isPayrollFocusActive', () => {
  it('est actif pour un compte client', () => {
    expect(isPayrollFocusActive({ role: 'rh', email: 'gestionnaire.paie@exemple.fr' })).toBe(true);
    expect(isPayrollFocusActive({ role: 'admin', email: 'admin.societe@exemple.fr' })).toBe(true);
  });

  it('est inactif pour un administrateur plateforme', () => {
    expect(isPayrollFocusActive({ role: 'rh', is_platform_admin: true })).toBe(false);
    expect(isPayrollFocusActive({ role: 'rh', is_super_admin: true })).toBe(false);
  });

  it('est inactif pour un e-mail de la liste de contournement, quelle que soit la casse', () => {
    expect(isPayrollFocusActive({ role: 'rh', email: 'alexandreandre2004@gmail.com' })).toBe(false);
    expect(isPayrollFocusActive({ role: 'rh', email: 'Alexandreandre2004@GMAIL.com ' })).toBe(false);
  });

  it('est inactif sans utilisateur', () => {
    expect(isPayrollFocusActive(null)).toBe(false);
    expect(isPayrollFocusActive(undefined)).toBe(false);
  });

  it('est inactif pour tous quand le site le coupe (VITE_PAYROLL_FOCUS=off, 26/12)', () => {
    vi.stubEnv('VITE_PAYROLL_FOCUS', 'off');
    try {
      expect(isPayrollFocusActive({ role: 'rh', email: 'gestionnaire.paie@exemple.fr' })).toBe(false);
    } finally {
      vi.unstubAllEnvs();
    }
    expect(isPayrollFocusActive({ role: 'rh', email: 'gestionnaire.paie@exemple.fr' })).toBe(true);
  });
});

describe('modePaieCoupeSurCeSite', () => {
  it('ne coupe que sur « off »', () => {
    expect(modePaieCoupeSurCeSite({ VITE_PAYROLL_FOCUS: 'off' })).toBe(true);
    expect(modePaieCoupeSurCeSite({ VITE_PAYROLL_FOCUS: ' OFF ' })).toBe(true);
    expect(modePaieCoupeSurCeSite({ VITE_PAYROLL_FOCUS: 'on' })).toBe(false);
    expect(modePaieCoupeSurCeSite({})).toBe(false);
  });
});

const teamGroups = [
  { items: [{ url: '/analytics' }] },
  {
    label: 'Effectifs',
    items: [
      { url: '/employees' },
      { url: '/recruitment' },
      { url: '/onboarding' },
      { url: '/employee-exits' },
      { url: '/trial-periods' },
      { url: '/teams' },
    ],
  },
  { label: 'Suivi documents', items: [{ url: '/documents' }, { url: '/residence-permits' }] },
];

const gestionGroups = [
  {
    items: [
      { url: '/analytics-gestion' },
      { url: '/badgeuse-rh' },
      { url: '/schedules' },
      { url: '/planning' },
      { url: '/augmentations-et-promotions' },
      { url: '/users' },
    ],
  },
];

const paieGroups = [
  { items: [{ url: '/analytics-paie' }] },
  {
    workflow: true,
    items: [
      { url: '/schedules' },
      { url: '/leaves' },
      { url: '/suivi-ijss' },
      { url: '/suivi-temps-travail' },
      { url: '/suivi-cet' },
      { url: '/expenses' },
      { url: '/saisies' },
      { url: '/salary-seizures' },
      { url: '/salary-advances' },
      { url: '/employee-loans' },
    ],
  },
  {
    label: 'Outils paie',
    items: [
      { url: '/simulation' },
      { url: '/rates' },
      { url: '/taux-pas' },
      { url: '/exports' },
      { url: '/payroll' },
      { url: '/dsn-import' },
    ],
  },
];

const urlsOf = (groups: { items: { url: string }[] }[]) =>
  groups.flatMap((g) => g.items.map((i) => i.url));

describe('restrictToPayrollFocus', () => {
  it('ne garde que Collaborateurs et Départs dans la section Effectifs', () => {
    const out = restrictToPayrollFocus('team', teamGroups);
    expect(urlsOf(out)).toEqual(['/employees', '/employee-exits']);
  });

  it('ne garde de Gestion que les augmentations', () => {
    expect(urlsOf(restrictToPayrollFocus('gestion', gestionGroups))).toEqual([
      '/augmentations-et-promotions',
    ]);
  });

  it('écarte du parcours paie Analytics et CET, mais garde les prêts employeur et le Suivi IJSS', () => {
    const out = restrictToPayrollFocus('paie', paieGroups);
    expect(urlsOf(out)).not.toContain('/analytics-paie');
    expect(urlsOf(out)).toContain('/suivi-ijss');
    expect(urlsOf(out)).not.toContain('/suivi-cet');
    expect(urlsOf(out)).toContain('/employee-loans');
    expect(urlsOf(out)).toContain('/dsn-import');
    expect(urlsOf(out)).toHaveLength(15);
  });

  it('conserve les métadonnées de groupe', () => {
    const out = restrictToPayrollFocus('paie', paieGroups);
    expect(out.find((g) => g.label === 'Outils paie')).toBeDefined();
    expect(out.find((g) => (g as { workflow?: boolean }).workflow)).toBeDefined();
  });

  it('supprime les groupes devenus vides', () => {
    const out = restrictToPayrollFocus('paie', paieGroups);
    expect(out).toHaveLength(2);
  });

  it('ne mute pas les groupes reçus', () => {
    const before = urlsOf(paieGroups).length;
    restrictToPayrollFocus('paie', paieGroups);
    expect(urlsOf(paieGroups)).toHaveLength(before);
  });

  it('produit exactement les 20 URL du périmètre, toutes sections confondues', () => {
    const all = [
      '/',
      ...urlsOf(restrictToPayrollFocus('team', teamGroups)),
      ...urlsOf(restrictToPayrollFocus('gestion', gestionGroups)),
      ...urlsOf(restrictToPayrollFocus('paie', paieGroups)),
      // « Mon entreprise » n'est pas dans les groupes statiques : la barre
      // latérale l'injecte avec le nom de la société active.
      '/company',
    ];
    expect(new Set(all)).toEqual(new Set(PAYROLL_FOCUS_NAV_URLS));
  });
});

describe('routes du circuit de validation manager', () => {
  it('laisse atteignables les files de validation', () => {
    expect(isPayrollFocusAllowed('/approvals')).toBe(true);
    expect(isPayrollFocusAllowed('/leave-requests')).toBe(true);
    expect(isPayrollFocusAllowed('/cet-requests')).toBe(true);
  });

  it('ne les fait pas apparaître dans le menu RH', () => {
    for (const url of ['/approvals', '/leave-requests', '/cet-requests']) {
      expect(PAYROLL_FOCUS_NAV_URLS).not.toContain(url);
    }
    expect(PAYROLL_FOCUS_NAV_URLS).toHaveLength(20);
  });

  it('garde bloqués les modules hors paie, y compris pour les directeurs', () => {
    for (const url of ['/planning', '/formation', '/analytics']) {
      expect(isPayrollFocusAllowed(url)).toBe(false);
    }
  });
});

describe('renvoi hors du mode paie — jamais muet', () => {
  it('le renvoi à l’accueil porte la page demandée, et l’accueil le dit', () => {
    const etat = etatHorsModePaie('/onboarding');
    expect(messageHorsModePaie(etat)).toBe(
      'Cette page ne fait pas partie du mode paie. Retour à l’accueil : le menu liste les écrans de la paie.',
    );
  });

  it('se tait sans renvoi', () => {
    expect(messageHorsModePaie(null)).toBeNull();
    expect(messageHorsModePaie({ from: '/x' })).toBeNull();
    expect(messageHorsModePaie({ horsModePaie: 42 })).toBeNull();
  });
});
