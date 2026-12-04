import { changementPcsDe } from '@/features/pcs-ese/pcsEse';
import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { CheckCircle2, Loader2, X } from 'lucide-react';

import { getSalaryHistory } from '@/api/augmentations';
import {
  salaireVerrouille,
  texteSalairePlanifie,
} from '@/features/employee-detail/components/salaireDate';
import { updateEmployee } from '@/api/employees';
import * as collectiveAgreementsApi from '@/api/collectiveAgreements';
import { mutuelleTypesApi, type MutuelleType } from '@/api/mutuelleTypes';
import { getPscSettings } from '@/api/pscSettings';
import { getTeams } from '@/api/teams';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Form } from '@/components/ui/form';
import { toast } from '@/components/ui/use-toast';
import { ConfirmationIbanDialog } from '@/components/employees/ConfirmationIbanDialog';
import { avertissementIban, normalizeIban, problemeIbanSaisi } from '@/lib/iban';
import { EmployeeProfileEditForm } from '@/features/employee-detail/components/EmployeeProfileEditForm';
import {
  buildDefaultValues,
  buildUpdatePayload,
  optionsDeClassification,
} from '@/features/employee-detail/components/employeeProfileFormUtils';
import {
  employeeProfileEditSchema,
  type EmployeeProfileEditFormValues,
} from '@/features/employee-detail/components/employeeProfileEditSchema';
import type { Employee } from '@/features/employee-detail/types';
import { champsRefuses } from '@/features/employee-detail/components/champsRefuses';
import { usePrevoyanceDOffice } from '@/features/employees/components/usePrevoyanceDOffice';
import { useActiveCompanyId } from '@/hooks/queries/useCompanyId';
import { queryKeys } from '@/lib/queryKeys';
import { sortAffiliatedCompanyAgreements } from '@/lib/companyCollectiveAgreementUtils';

export type EmployeeProfileEditVariant = 'onboarding' | 'edit';

export interface EmployeeProfileEditDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  employeeId: string;
  employee: Employee;
  variant: EmployeeProfileEditVariant;
  onSuccess: (employee: Employee) => void;
  payrollFocus?: boolean;
}

export function EmployeeProfileEditDialog({
  open,
  onOpenChange,
  employeeId,
  employee,
  variant,
  onSuccess,
  payrollFocus = false,
}: EmployeeProfileEditDialogProps) {
  const companyId = useActiveCompanyId();
  const queryClient = useQueryClient();
  const [companyAgreements, setCompanyAgreements] = useState<
    collectiveAgreementsApi.CompanyCollectiveAgreementWithDetails[]
  >([]);
  const [classificationsCc, setClassificationsCc] = useState<
    collectiveAgreementsApi.ClassificationConventionnelle[]
  >([]);
  const [activeTeams, setActiveTeams] = useState<Awaited<ReturnType<typeof getTeams>>['teams']>([]);
  const [availableMutuelles, setAvailableMutuelles] = useState<MutuelleType[]>([]);
  const [loadingMutuelles, setLoadingMutuelles] = useState(false);
  const [companyOrganismeLabel, setCompanyOrganismeLabel] = useState<string | null>(null);

  const historiqueSalaire = useQuery({
    queryKey: ['salary-history', employeeId, companyId],
    queryFn: () => getSalaryHistory(employeeId, companyId as string),
    enabled: open && Boolean(companyId),
  });
  const salaireFige = salaireVerrouille(historiqueSalaire.data);
  const salairePlanifie = texteSalairePlanifie(historiqueSalaire.data, new Date());

  const defaultValues = useMemo(() => buildDefaultValues(employee), [employee]);
  const wasOnboarding = employee.employment_status === 'en_onboarding';

  const form = useForm<EmployeeProfileEditFormValues>({
    resolver: zodResolver(employeeProfileEditSchema),
    defaultValues,
  });

  const selectedCcId = form.watch('collective_agreement_id');
  // Statut changé à l'écran : la prévoyance de la nouvelle catégorie, d'office (04/12/2026).
  // La catégorie se lit comme au serveur : statut, type de contrat, classification de la fiche.
  usePrevoyanceDOffice({
    form,
    namePrefix: 'specificites_paie.prevoyance',
    fiche: {
      statut: form.watch('statut'),
      contract_type: form.watch('contract_type'),
      classification_conventionnelle: employee.classification_conventionnelle,
      specificites_paie: employee.specificites_paie,
    },
    mode: 'edition',
    actif: open,
  });

  useEffect(() => {
    if (open) {
      form.reset(buildDefaultValues(employee));
    }
  }, [open, employee, form]);

  useEffect(() => {
    if (!open) return;
    collectiveAgreementsApi.getMyCompanyAgreements()
      .then((res) => {
        // D5 : la convention de la fiche reste celle du salarié ; le formulaire
        // avertit si elle n'est pas dans la liste de la société (ou s'il n'y en a pas).
        setCompanyAgreements(sortAffiliatedCompanyAgreements(res.data ?? []));
      })
      .catch(() => setCompanyAgreements([]));
    getTeams(false)
      .then((res) => setActiveTeams(res.teams ?? []))
      .catch(() => setActiveTeams([]));
    setLoadingMutuelles(true);
    mutuelleTypesApi.getMutuelleTypes()
      .then((list) => setAvailableMutuelles(list.filter((m) => m.is_active)))
      .catch(() => setAvailableMutuelles([]))
      .finally(() => setLoadingMutuelles(false));
    getPscSettings()
      .then((psc) => setCompanyOrganismeLabel(psc.mutuelle_organisme_label ?? null))
      .catch(() => setCompanyOrganismeLabel(null));
  }, [open]);

  useEffect(() => {
    if (!open || !selectedCcId) {
      setClassificationsCc([]);
      return;
    }
    collectiveAgreementsApi.getClassifications(selectedCcId)
      .then((res) => setClassificationsCc(res.data ?? []))
      .catch(() => setClassificationsCc([]));
  }, [open, selectedCcId]);

  const saveMutation = useMutation({
    mutationFn: (values: EmployeeProfileEditFormValues) =>
      updateEmployee(employeeId, buildUpdatePayload(values, employee, { salaireVerrouille: salaireFige })),
    onSuccess: (updated, values) => {
      onSuccess(updated);
      if (companyId) {
        queryClient.invalidateQueries({ queryKey: queryKeys.onboardingHubDashboard(companyId) });
        queryClient.invalidateQueries({ queryKey: queryKeys.employees(companyId) });
        // La fiche est d'abord remplacée par la réponse de l'enregistrement,
        // puis relue : si un champ manquait à cette réponse, l'écran ne
        // resterait pas faux (salarié 130, 12/09 : fin de contrat enregistrée
        // mais jamais affichée).
        queryClient.invalidateQueries({ queryKey: queryKeys.employee(companyId, employeeId) });
      }
      onOpenChange(false);
      const nowComplete =
        updated.profile_complete !== false && !(updated.missing_payroll_fields?.length);
      // Une clé d'IBAN fausse n'empêche pas d'enregistrer : le message le redit
      // (un seul message à la fois à l'écran, celui-ci passe devant).
      const avertissement = avertissementIban(
        values.coordonnees_bancaires.iban,
        values.salary_payment_method,
      );
      if (avertissement) {
        toast({ title: 'Fiche enregistrée, IBAN à vérifier', description: avertissement, variant: 'warning' });
      } else if (variant === 'onboarding' && nowComplete) {
        toast({
          title: 'Fiche complétée',
          description: wasOnboarding
            ? 'Le collaborateur est maintenant actif et prêt pour la paie.'
            : 'Les informations paie sont à jour.',
        });
      } else if (variant === 'edit') {
        toast({ title: 'Fiche mise à jour', description: 'Les informations ont été enregistrées.' });
      } else {
        toast({
          title: 'Informations enregistrées',
          description: 'Il reste des éléments à compléter sur la fiche.',
        });
      }
    },
    onError: (error: unknown) => {
      const detail =
        error &&
        typeof error === 'object' &&
        'response' in error &&
        (error as { response?: { data?: { detail?: string } } }).response?.data?.detail;
      toast({
        title: 'Enregistrement impossible',
        description: typeof detail === 'string' ? detail : 'Vérifiez les champs saisis.',
        variant: 'destructive',
      });
    },
  });

  // IBAN faux (clé, longueur) : confirmation explicite avant d'enregistrer (04/12/2026).
  const [ibanAConfirmer, setIbanAConfirmer] = useState<EmployeeProfileEditFormValues | null>(null);
  const enregistrer = (values: EmployeeProfileEditFormValues) => {
    const iban = normalizeIban(values.coordonnees_bancaires.iban);
    const avant = normalizeIban(employee.coordonnees_bancaires?.iban ?? '');
    // Un IBAN faux déjà sur la fiche (import) ne redemande rien : le bandeau de la fiche le dit.
    if (iban !== avant && problemeIbanSaisi(iban, values.salary_payment_method)) {
      setIbanAConfirmer(values);
      return;
    }
    saveMutation.mutate(values);
  };

  const fullName = `${employee.first_name} ${employee.last_name}`.trim();
  const title =
    variant === 'onboarding'
      ? `Finaliser l'onboarding — ${fullName}`
      : `Modifier la fiche — ${fullName}`;
  const description =
    variant === 'onboarding'
      ? 'Complétez la fiche en une seule fois pour finaliser l\'intégration du collaborateur.'
      : 'Modifiez les informations administratives, contractuelles et paie du collaborateur.';

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>

        <Form {...form}>
          <form
            className="space-y-6"
            onSubmit={form.handleSubmit(
              enregistrer,
              // Un champ refusé peut ne pas être affiché (sections masquées en
              // mode paie) : l'enregistrement ne doit jamais échouer en silence.
              (erreurs) =>
                toast({
                  title: 'Enregistrement impossible',
                  description: champsRefuses(erreurs).join(' · ') || 'Vérifiez les champs saisis.',
                  variant: 'destructive',
                }),
            )}
          >
            <EmployeeProfileEditForm
              control={form.control}
              companyAgreements={companyAgreements}
              classificationsCc={optionsDeClassification(classificationsCc, employee)}
              activeTeams={activeTeams}
              availableMutuelles={availableMutuelles}
              loadingMutuelles={loadingMutuelles}
              companyOrganismeLabel={companyOrganismeLabel}
              payrollFocus={payrollFocus}
              salaireVerrouille={salaireFige}
              salairePlanifie={salairePlanifie}
              employeeId={employeeId}
              changementPcs={changementPcsDe(employee.classification_conventionnelle)}
              fichePrevoyance={{
                classification_conventionnelle: employee.classification_conventionnelle,
                specificites_paie: employee.specificites_paie,
              }}
              titreSejour={{
                is_subject_to_residence_permit: employee.is_subject_to_residence_permit,
                residence_permit_status: employee.residence_permit_status,
                residence_permit_expiry_date: employee.residence_permit_expiry_date,
              }}
            />

            <DialogFooter className="gap-2 sm:gap-0">
              <Button
                type="button"
                variant="outline"
                onClick={() => onOpenChange(false)}
                disabled={saveMutation.isPending}
              >
                <X className="mr-1.5 h-4 w-4" aria-hidden />
                Fermer
              </Button>
              <Button type="submit" disabled={saveMutation.isPending}>
                {saveMutation.isPending ? (
                  <>
                    <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden />
                    Enregistrement…
                  </>
                ) : (
                  <>
                    <CheckCircle2 className="mr-2 h-4 w-4" aria-hidden />
                    {variant === 'onboarding' ? 'Enregistrer et finaliser' : 'Enregistrer'}
                  </>
                )}
              </Button>
            </DialogFooter>
          </form>
        </Form>
        <ConfirmationIbanDialog
          probleme={
            ibanAConfirmer
              ? problemeIbanSaisi(
                  ibanAConfirmer.coordonnees_bancaires.iban,
                  ibanAConfirmer.salary_payment_method,
                )
              : null
          }
          onConfirmer={() => {
            if (ibanAConfirmer) saveMutation.mutate(ibanAConfirmer);
            setIbanAConfirmer(null);
          }}
          onCorriger={() => {
            setIbanAConfirmer(null);
            setTimeout(() => form.setFocus('coordonnees_bancaires.iban'), 0);
          }}
        />
      </DialogContent>
    </Dialog>
  );
}
