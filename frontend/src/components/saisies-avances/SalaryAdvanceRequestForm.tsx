// frontend/src/components/saisies-avances/SalaryAdvanceRequestForm.tsx

import { log } from '@/lib/logger';
import { useState, useEffect } from 'react';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { Checkbox } from '@/components/ui/checkbox';
import { Alert, AlertDescription } from "@/components/ui/alert";
import { useToast } from "@/components/ui/use-toast";
import { Info, Loader2 } from "lucide-react";
import { createSalaryAdvance, getEmployeeAdvanceAvailable, getMyAdvanceAvailable } from '@/api/saisiesAvances';
import type { AdvanceAvailableAmount, AdvanceType, SalaryAdvance, SalaryAdvanceCreate } from '@/api/saisiesAvances';
import { anneeEtMois, estDUnMoisPasse, phraseApresLeGeste, phraseBulletinDuVersement } from './correctionAvance';
import { useAuth } from '@/contexts/AuthContext';
import apiClient from '@/api/apiClient';
import { AdvanceAvailableSummary } from '@/components/saisies-avances/AdvanceAvailableSummary';
import { formatCurrency } from '@/lib/employeeDashboardUtils';
import {
  ADVANCE_TYPE_DESCRIPTIONS,
  ADVANCE_TYPE_LABELS,
} from '@/lib/employeeSalaryAdvancesUtils';
import { nomAffiche, trierSalaries } from '@/lib/employeeName';

interface Employee {
  id: string;
  first_name: string;
  last_name: string;
  nom_usage?: string | null;
}

interface SalaryAdvanceRequestFormProps {
  onClose: () => void;
  /** L'avance créée (avec `a_regenerer` quand un brouillon est à régénérer). */
  onSuccess: (creee?: SalaryAdvance) => void;
  employeeId?: string;
  hideEmployeeSelector?: boolean;
  defaultRequestedDate?: string;
}

const RH_ADVANCE_TYPES: AdvanceType[] = [
  'avance_salaire',
  'acompte_salaire',
  'acompte_prime',
];

const EMPLOYEE_ADVANCE_TYPES: AdvanceType[] = ['avance_salaire', 'acompte_salaire'];

export function SalaryAdvanceRequestForm({
  onClose,
  onSuccess,
  employeeId,
  hideEmployeeSelector = false,
  defaultRequestedDate,
}: SalaryAdvanceRequestFormProps) {
  const { toast } = useToast();
  const { user } = useAuth();
  const isEmployeeRequest = hideEmployeeSelector && user?.role === 'collaborateur';
  const allowedTypes = isEmployeeRequest ? EMPLOYEE_ADVANCE_TYPES : RH_ADVANCE_TYPES;

  const [isLoading, setIsLoading] = useState(false);
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [availableAmount, setAvailableAmount] = useState<number | null>(null);
  const [availableDetails, setAvailableDetails] = useState<AdvanceAvailableAmount | null>(null);
  const [formData, setFormData] = useState<Partial<SalaryAdvanceCreate>>({
    employee_id: employeeId,
    requested_date: defaultRequestedDate,
    advance_type: 'avance_salaire',
    repayment_mode: 'single',
    repayment_months: 1,
    plafond_net_override: false,
  });
  const [overrideReason, setOverrideReason] = useState('');
  // Case « Déjà versé le … » (RH) : cochée d'office pour un mois passé, elle crée
  // le versement à cette date ; l'avance se retient sur le bulletin de ce mois.
  const [dejaVerse, setDejaVerse] = useState(false);
  const [dejaVerseTouche, setDejaVerseTouche] = useState(false);
  const [dateDuVersement, setDateDuVersement] = useState('');
  const [dateDuVersementTouchee, setDateDuVersementTouchee] = useState(false);
  // La RH accorde plus que le plafond habituel : l'écran l'avertit, la demande en garde la trace.
  const auDelaDuPlafond =
    !isEmployeeRequest &&
    (formData.advance_type ?? 'avance_salaire') !== 'acompte_prime' &&
    availableAmount !== null &&
    (formData.requested_amount ?? 0) > Number(availableAmount);

  useEffect(() => {
    if (employeeId) {
      setFormData((prev) => ({ ...prev, employee_id: employeeId }));
    }
  }, [employeeId]);

  useEffect(() => {
    if (defaultRequestedDate) {
      setFormData((prev) =>
        prev.requested_date ? prev : { ...prev, requested_date: defaultRequestedDate }
      );
    }
  }, [defaultRequestedDate]);

  useEffect(() => {
    const jour = formData.requested_date ?? '';
    if (!dateDuVersementTouchee) setDateDuVersement(jour);
    if (!dejaVerseTouche) setDejaVerse(!isEmployeeRequest && estDUnMoisPasse(jour));
  }, [formData.requested_date, dateDuVersementTouchee, dejaVerseTouche, isEmployeeRequest]);

  useEffect(() => {
    if (!hideEmployeeSelector) {
      const fetchEmployees = async () => {
        try {
          const response = await apiClient.get('/api/employees');
          setEmployees(trierSalaries(response.data as Employee[] | undefined));
        } catch (error) {
          log.error('Erreur chargement employés:', error);
        }
      };
      void fetchEmployees();
    }
  }, [hideEmployeeSelector]);

  useEffect(() => {
    const advanceType = formData.advance_type ?? 'avance_salaire';
    if (advanceType === 'acompte_prime') {
      setAvailableAmount(null);
      setAvailableDetails(null);
      return;
    }

    const fetchAvailable = async () => {
      if (hideEmployeeSelector) {
        try {
          const available = await getMyAdvanceAvailable(advanceType);
          setAvailableDetails(available);
          setAvailableAmount(Number(available.available_amount || 0));
        } catch (error) {
          log.error('Erreur calcul montant disponible:', error);
          setAvailableAmount(null);
          setAvailableDetails(null);
        }
        return;
      }
      const targetEmployeeId = formData.employee_id || employeeId;
      if (!targetEmployeeId) {
        setAvailableAmount(null);
        setAvailableDetails(null);
        return;
      }
      try {
        // Mois lu dans le texte (AAAA-MM-JJ), sans passer par un fuseau.
        const now = new Date();
        const { year, month } = formData.requested_date
          ? anneeEtMois(formData.requested_date)
          : { year: now.getFullYear(), month: now.getMonth() + 1 };
        const available = await getEmployeeAdvanceAvailable(targetEmployeeId, {
          year,
          month,
          advance_type: advanceType,
        });
        setAvailableDetails(available);
        setAvailableAmount(Number(available.available_amount || 0));
      } catch (error) {
        log.error('Erreur calcul montant disponible:', error);
        setAvailableAmount(null);
        setAvailableDetails(null);
      }
    };
    void fetchAvailable();
  }, [
    formData.employee_id,
    formData.requested_date,
    formData.advance_type,
    employeeId,
    hideEmployeeSelector,
  ]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const finalEmployeeId = employeeId || formData.employee_id;
    const advanceType = formData.advance_type ?? 'avance_salaire';

    if (!finalEmployeeId || !formData.requested_amount || !formData.requested_date) {
      toast({
        title: "Erreur",
        description: "Veuillez remplir tous les champs obligatoires.",
        variant: "destructive",
      });
      return;
    }

    if (advanceType === 'acompte_prime' && !formData.prime_label?.trim()) {
      toast({
        title: "Erreur",
        description: "Le libellé de la prime est obligatoire pour un acompte sur prime.",
        variant: "destructive",
      });
      return;
    }

    // Le salarié reste au plafond ; la RH est avertie, jamais bloquée (R139, 11/11/2026).
    if (
      isEmployeeRequest &&
      advanceType !== 'acompte_prime' &&
      availableAmount !== null &&
      formData.requested_amount > Number(availableAmount)
    ) {
      toast({
        title: "Erreur",
        description: `Le montant demandé dépasse le disponible (${formatCurrency(availableAmount)}).`,
        variant: "destructive",
      });
      return;
    }

    const versementDeclare = !isEmployeeRequest && dejaVerse;
    if (versementDeclare && !dateDuVersement) {
      toast({
        title: "Erreur",
        description: "Indiquez la date du versement, ou décochez « Déjà versé ».",
        variant: "destructive",
      });
      return;
    }

    setIsLoading(true);
    try {
      const submitData: SalaryAdvanceCreate = {
        ...formData,
        employee_id: finalEmployeeId,
        advance_type: advanceType,
        plafond_net_override: auDelaDuPlafond,
        plafond_net_override_reason: auDelaDuPlafond && overrideReason.trim()
          ? overrideReason.trim()
          : undefined,
        deja_verse_le: versementDeclare ? dateDuVersement : undefined,
      } as SalaryAdvanceCreate;

      const creee = await createSalaryAdvance(submitData);
      toast({
        title: "Succès",
        description: isEmployeeRequest
          ? "Demande envoyée pour validation."
          : versementDeclare
            ? [
                `Avance enregistrée, versée le ${dateDuVersement.split('-').reverse().join('/')}.`,
                phraseApresLeGeste(creee) ?? phraseBulletinDuVersement(dateDuVersement),
              ].join(' ')
            : "Avance enregistrée et approuvée. Elle sera retenue sur un bulletin une fois son versement enregistré.",
      });
      onSuccess(creee);
    } catch (error: unknown) {
      const detail =
        error && typeof error === 'object' && 'response' in error
          ? (error as { response?: { data?: { detail?: string } } }).response?.data?.detail
          : undefined;
      toast({
        title: "Erreur",
        description: detail || "Impossible de créer la demande.",
        variant: "destructive",
      });
    } finally {
      setIsLoading(false);
    }
  };

  const advanceType = formData.advance_type ?? 'avance_salaire';
  const dialogTitle = isEmployeeRequest ? "Nouvelle demande" : 'Nouvelle avance ou acompte';

  const applyMaxAmount = () => {
    if (availableAmount !== null && availableAmount > 0) {
      setFormData((prev) => ({ ...prev, requested_amount: availableAmount }));
    }
  };

  const submitDisabled =
    isLoading ||
    (isEmployeeRequest && advanceType !== 'acompte_prime' && availableAmount === 0);

  const maxFromNet = Number(availableDetails?.max_advance_from_net ?? 0);

  return (
    <Dialog open={true} onOpenChange={onClose}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>{dialogTitle}</DialogTitle>
        </DialogHeader>
        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <Label>Nature *</Label>
            <Select
              value={advanceType}
              onValueChange={(value: AdvanceType) => {
                if (value === 'acompte_prime') setOverrideReason('');
                setFormData({ ...formData, advance_type: value });
              }}
            >
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {allowedTypes.map((type) => (
                  <SelectItem key={type} value={type}>
                    {ADVANCE_TYPE_LABELS[type]}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <p className="mt-1 text-xs text-muted-foreground">
              {ADVANCE_TYPE_DESCRIPTIONS[advanceType]}
            </p>
          </div>

          {!hideEmployeeSelector && (
            <div>
              <Label>Employé *</Label>
              <Select
                value={formData.employee_id || ''}
                onValueChange={(value) => setFormData({ ...formData, employee_id: value })}
              >
                <SelectTrigger>
                  <SelectValue placeholder="Sélectionner un employé" />
                </SelectTrigger>
                <SelectContent>
                  {employees.map((emp) => (
                    <SelectItem key={emp.id} value={emp.id}>
                      {nomAffiche(emp)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          )}

          {advanceType === 'acompte_prime' && (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <Label>Libellé de la prime *</Label>
                <Input
                  value={formData.prime_label || ''}
                  onChange={(e) => setFormData({ ...formData, prime_label: e.target.value })}
                  placeholder="Prime annuelle 2026"
                />
              </div>
              <div>
                <Label>Montant estimé (optionnel)</Label>
                <Input
                  type="number"
                  step="0.01"
                  min="0"
                  value={formData.prime_expected_amount ?? ''}
                  onChange={(e) =>
                    setFormData({
                      ...formData,
                      prime_expected_amount: parseFloat(e.target.value) || undefined,
                    })
                  }
                  placeholder="6000.00"
                />
              </div>
            </div>
          )}

          {availableAmount !== null && availableDetails && advanceType !== 'acompte_prime' && (
            <Alert>
              <Info className="h-4 w-4" />
              <AlertDescription>
                <AdvanceAvailableSummary data={availableDetails} variant="inline" />
              </AlertDescription>
            </Alert>
          )}

          {advanceType === 'acompte_prime' && (
            <Alert>
              <Info className="h-4 w-4" />
              <AlertDescription>
                Montant libre — l’acompte sera soldé lors du calcul définitif de la prime.
              </AlertDescription>
            </Alert>
          )}

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor="avance-montant">Montant demandé (€) *</Label>
              <div className="flex gap-2">
                <Input
                  id="avance-montant"
                  type="number"
                  step="0.01"
                  min="0"
                  className="flex-1"
                  value={formData.requested_amount ?? ''}
                  onChange={(e) =>
                    setFormData({
                      ...formData,
                      requested_amount: parseFloat(e.target.value) || undefined,
                    })
                  }
                  placeholder="0.00"
                />
                {isEmployeeRequest &&
                  advanceType !== 'acompte_prime' &&
                  availableAmount !== null &&
                  availableAmount > 0 && (
                    <Button type="button" variant="outline" onClick={applyMaxAmount}>
                      Maximum
                    </Button>
                  )}
              </div>
            </div>

            <div>
              <Label htmlFor="avance-date-demandee">Date de versement souhaitée *</Label>
              <Input
                id="avance-date-demandee"
                type="date"
                value={formData.requested_date || ''}
                onChange={(e) => setFormData({ ...formData, requested_date: e.target.value })}
              />
            </div>
          </div>

          {!isEmployeeRequest && (
            <div className="space-y-2 rounded-md border p-3">
              <div className="flex items-center gap-2">
                <Checkbox
                  id="avance-deja-versee"
                  checked={dejaVerse}
                  onCheckedChange={(valeur) => {
                    setDejaVerseTouche(true);
                    setDejaVerse(valeur === true);
                  }}
                />
                <Label htmlFor="avance-deja-versee" className="font-normal">
                  Déjà versé le
                </Label>
                <Input
                  id="avance-date-versement"
                  type="date"
                  className="w-[170px]"
                  value={dateDuVersement}
                  disabled={!dejaVerse}
                  onChange={(e) => {
                    setDateDuVersementTouchee(true);
                    setDateDuVersement(e.target.value);
                  }}
                  aria-label="Date du versement"
                />
              </div>
              <p className="text-xs text-muted-foreground">
                {dejaVerse
                  ? dateDuVersement
                    ? `Le versement est enregistré à cette date. ${phraseBulletinDuVersement(dateDuVersement)}`
                    : 'Indiquez la date du versement.'
                  : "Pas encore versé : l'avance ne sera retenue sur aucun bulletin tant que son versement n'est pas enregistré."}
              </p>
            </div>
          )}

          {auDelaDuPlafond && (
            <Alert className="border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-700 dark:bg-amber-950 dark:text-amber-100">
              <Info className="h-4 w-4" />
              <AlertDescription className="space-y-2">
                <p>
                  Au-delà du plafond habituel ({formatCurrency(Number(availableAmount))}
                  {maxFromNet > 0 ? `, moitié du net : ${formatCurrency(maxFromNet)}` : ''}).
                  La loi donne au salarié qui le demande un acompte égal, pour une quinzaine, à
                  la moitié de son salaire mensuel (Code du travail, art. L3242-1) : au-delà,
                  c'est l'entreprise qui décide. Une avance se rembourse par retenues d'au plus
                  un dixième du salaire (art. L3251-3).
                </p>
                <div>
                  <Label>Motif du dépassement (optionnel)</Label>
                  <Textarea
                    value={overrideReason}
                    onChange={(e) => setOverrideReason(e.target.value)}
                    placeholder="Accord direction, urgence personnelle…"
                    rows={2}
                  />
                </div>
              </AlertDescription>
            </Alert>
          )}

          <div>
            <Label>Motif (optionnel)</Label>
            <Textarea
              value={formData.request_comment || ''}
              onChange={(e) => setFormData({ ...formData, request_comment: e.target.value })}
              placeholder="Motif de la demande..."
            />
          </div>

          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Annuler
            </Button>
            <Button type="submit" disabled={submitDisabled}>
              {isLoading && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
              {isEmployeeRequest ? 'Créer la demande' : 'Créer'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
