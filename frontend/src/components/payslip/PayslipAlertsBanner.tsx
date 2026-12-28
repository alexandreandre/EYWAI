import { AlertTriangle, Info } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import type { PayslipBulletinData } from '@/api/payslips';
import { NET_SUPERIEUR_BRUT_LABEL } from '@/lib/payslipNetBrutAlert';
import { alerteDuDixiemeMasquee } from '@/features/payroll/utils/alerteDuDixieme';
import { lienDeLAlerte } from '@/features/payroll/utils/lienDeLAlerte';

const PRIME_ANCIENNETE_ALERT_LABELS: Record<string, string> = {
  prime_anciennete_classification_manquante:
    'Prime d\'ancienneté : classification conventionnelle (classe) manquante sur la fiche salarié.',
  prime_anciennete_vp_zone_introuvable:
    'Prime d\'ancienneté : valeur du point introuvable pour la zone géographique de l\'établissement.',
  prime_anciennete_prorata_zero:
    'Prime d\'ancienneté nulle : temps de travail du mois insuffisant (sans maintien de salaire).',
  prime_anciennete_non_applicable_cadre:
    'Prime d\'ancienneté non applicable : statut cadre exclu par la convention collective.',
  prime_anciennete_sans_pointage:
    'Prime d\'ancienneté : mois sans pointage — prorata appliqué selon la politique entreprise.',
  prime_anciennete_non_eligible:
    'Prime d\'ancienneté non applicable pour ce salarié (ancienneté ou statut).',
};

type EngineAlert = {
  code?: string;
  message?: string;
  critique?: boolean;
  severity?: string;
};

function collectAlerts(data: PayslipBulletinData | null | undefined): Array<{
  id: string;
  code?: string;
  message: string;
  critical: boolean;
}> {
  if (!data) return [];

  const out: Array<{ id: string; code?: string; message: string; critical: boolean }> = [];

  for (const raw of (data.alertes_baremes as EngineAlert[] | undefined) ?? []) {
    const code = String(raw.code ?? '').trim();
    if (alerteDuDixiemeMasquee(code, data)) continue;
    const message =
      code === 'net_superieur_brut'
        ? NET_SUPERIEUR_BRUT_LABEL
        : PRIME_ANCIENNETE_ALERT_LABELS[code] ??
          String(raw.message ?? '').trim();
    if (!message) continue;
    out.push({
      id: `bareme-${code || out.length}`,
      code,
      message,
      critical: Boolean(raw.critique),
    });
  }

  for (const msg of data.synthese_net?.alertes_maintien ?? []) {
    const message = String(msg).trim();
    if (!message) continue;
    out.push({
      id: `maintien-${out.length}`,
      code: 'maintien_salaire',
      message,
      critical: false,
    });
  }

  const sn = data.synthese_net;
  if (sn?.subrogation_active && sn.ijss_source === 'theorique') {
    out.push({
      id: 'ijss-theorique',
      code: 'ijss_theorique',
      message:
        'IJSS théoriques sur ce bulletin — saisissez les IJ reçues dans Arrêts & IJ avant clôture paie.',
      critical: false,
    });
  }

  return out;
}

export function PayslipAlertsBanner({
  data,
  employeeId,
  mois,
}: {
  data: PayslipBulletinData | null | undefined;
  /** Pour mener une alerte de fiche (mutuelle, IBAN…) à la fiche du salarié. */
  employeeId?: string | null;
  /** Le mois du bulletin : le calendrier et les primes s'ouvrent dessus. */
  mois?: { year: number; month: number } | null;
}) {
  const alerts = collectAlerts(data);
  if (alerts.length === 0) return null;

  const hasCritical = alerts.some((a) => a.critical);

  return (
    <Alert
      variant={hasCritical ? 'destructive' : 'default'}
      className={
        hasCritical
          ? undefined
          : 'border-amber-200 bg-amber-50 text-amber-950 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-100'
      }
    >
      {hasCritical ? (
        <AlertTriangle className="h-4 w-4" />
      ) : (
        <Info className="h-4 w-4 text-amber-600" />
      )}
      <AlertTitle>
        {hasCritical
          ? 'Alertes paie — action requise'
          : 'Alertes paie — à vérifier'}
      </AlertTitle>
      <AlertDescription>
        <ul className="mt-2 list-disc space-y-1 pl-4 text-sm">
          {alerts.map((alert) => {
            const lien = lienDeLAlerte(alert.code, employeeId, mois);
            return (
              <li key={alert.id}>
                {alert.message}
                {lien ? (
                  <>
                    {' '}
                    <Link to={lien.href} className="font-medium underline underline-offset-2">
                      {lien.libelle} →
                    </Link>
                  </>
                ) : null}
              </li>
            );
          })}
        </ul>
        <p className="mt-3 text-xs opacity-80">
          Consultez aussi l&apos;onglet Comparaison pour les écarts N-1 et les
          alertes de validation.
        </p>
      </AlertDescription>
    </Alert>
  );
}
