import { useState, useEffect, useMemo } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { useAuth } from "@/contexts/AuthContext";
import { useToast } from "@/components/ui/use-toast";
import { Loader2 } from "lucide-react";
import * as expensesApi from "@/api/expenses";
import apiClient from "@/api/apiClient";
import { log } from "@/lib/logger";
import axios from "axios";
import {
  computeVatBreakdown,
  DEFAULT_VAT_BY_EXPENSE_TYPE,
  EXPENSE_TYPES,
  formatVatRateLabel,
  parseVatRateInput,
  STANDARD_VAT_RATES,
  type VatRatePreset,
  isVatExemptExpenseType,
} from "@/lib/expenseVat";
import { lireNombre } from "@/lib/nombreSaisi";
import { nomAffiche, trierSalaries } from '@/lib/employeeName';

interface NewExpenseModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSuccess: () => void;
  /** Parcours RH : saisie directe pour un salarié, enregistrée et validée immédiatement. */
  showEmployeeSelector?: boolean;
  /** Mode édition : note existante à modifier (le justificatif reste inchangé). */
  expense?: {
    id: string;
    /** Avec `showEmployeeSelector`, la RH peut rattacher la note à un autre salarié. */
    employee_id?: string;
    date: string;
    amount: number;
    vat_rate?: number | null;
    type: expensesApi.ExpenseType;
    description?: string | null;
  } | null;
}

interface SelectableEmployee {
  id: string;
  first_name: string;
  last_name: string;
  nom_usage?: string | null;
}

const expenseTypes = EXPENSE_TYPES;

function presetFromRate(rate: number): VatRatePreset {
  if ((STANDARD_VAT_RATES as readonly number[]).includes(rate)) {
    return rate as VatRatePreset;
  }
  return "custom";
}

export function NewExpenseModal({
  isOpen,
  onClose,
  onSuccess,
  showEmployeeSelector = false,
  expense = null,
}: NewExpenseModalProps) {
  const enEdition = expense != null;
  const { user } = useAuth();
  const { toast } = useToast();
  const [employees, setEmployees] = useState<SelectableEmployee[]>([]);
  const [employeeId, setEmployeeId] = useState("");
  const [date, setDate] = useState("");
  const [amount, setAmount] = useState("");
  const [type, setType] = useState<expensesApi.ExpenseType | "">("");
  const [vatPreset, setVatPreset] = useState<VatRatePreset>(20);
  const [customVatRate, setCustomVatRate] = useState("");
  const [description, setDescription] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState("");

  const resetForm = () => {
    setEmployeeId("");
    setDate("");
    setAmount("");
    setType("");
    setVatPreset(20);
    setCustomVatRate("");
    setDescription("");
    setFile(null);
    setError("");
  };

  useEffect(() => {
    if (!isOpen) return;
    resetForm();
    if (expense) {
      setDate(expense.date?.slice(0, 10) ?? "");
      setAmount(String(expense.amount));
      setType(expense.type);
      if (expense.vat_rate == null) {
        // Taux inconnu (note d'avant la TVA) : exiger un choix explicite
        // plutôt que d'inventer 20 % de TVA déductible à l'export.
        setVatPreset("custom");
        setCustomVatRate("");
      } else {
        const preset = presetFromRate(expense.vat_rate);
        setVatPreset(preset);
        setCustomVatRate(preset === "custom" ? String(expense.vat_rate) : "");
      }
      setDescription(expense.description ?? "");
      setEmployeeId(expense.employee_id ?? "");
    }
  }, [isOpen, expense]);

  useEffect(() => {
    if (!isOpen || !showEmployeeSelector) return;
    const fetchEmployees = async () => {
      try {
        const response = await apiClient.get('/api/employees');
        setEmployees(trierSalaries(response.data as SelectableEmployee[] | undefined));
      } catch (error) {
        log.error('Erreur chargement employés:', error);
      }
    };
    void fetchEmployees();
  }, [isOpen, showEmployeeSelector]);

  const resolvedVatRate = useMemo(() => {
    if (vatPreset === "custom") {
      return parseVatRateInput(customVatRate);
    }
    return vatPreset;
  }, [vatPreset, customVatRate]);

  const vatPreview = useMemo(() => {
    const ttc = lireNombre(amount);
    if (ttc === null || ttc <= 0 || resolvedVatRate == null) return null;
    return computeVatBreakdown(ttc, resolvedVatRate);
  }, [amount, resolvedVatRate]);

  const handleTypeChange = (value: expensesApi.ExpenseType) => {
    setType(value);
    if (enEdition && !isVatExemptExpenseType(value)) {
      // En édition, ne pas écraser le taux réellement enregistré par la
      // suggestion du type — sauf exonération forcée (IK).
      return;
    }
    const suggested = DEFAULT_VAT_BY_EXPENSE_TYPE[value];
    const preset = presetFromRate(suggested);
    setVatPreset(preset);
    if (preset === "custom") {
      setCustomVatRate(String(suggested));
    } else {
      setCustomVatRate("");
    }
  };

  const handleSubmit = async () => {
    if (!user || !date || !amount || !type) {
      setError("Tous les champs (sauf description et justificatif) sont requis.");
      return;
    }
    if (showEmployeeSelector && !employeeId && !enEdition) {
      setError("Sélectionnez le salarié concerné.");
      return;
    }
    const amountTtc = lireNombre(amount);
    if (amountTtc === null || amountTtc <= 0) {
      setError("Indiquez un montant TTC valide.");
      return;
    }
    if (resolvedVatRate == null) {
      setError("Indiquez un taux de TVA valide (entre 0 et 100 %).");
      return;
    }

    setIsLoading(true);
    setError("");

    try {
      if (enEdition && expense) {
        // Édition : n'envoyer QUE ce qui a changé — un instantané périmé ne
        // doit pas réécrire des champs que personne n'a touchés.
        const patch: expensesApi.ExpenseUpdatePayload = {};
        if (date !== (expense.date?.slice(0, 10) ?? "")) patch.date = date;
        if (amountTtc !== expense.amount) patch.amount = amountTtc;
        if (resolvedVatRate !== (expense.vat_rate ?? null))
          patch.vat_rate = resolvedVatRate;
        if (type !== expense.type) patch.type = type;
        if (description !== (expense.description ?? ""))
          patch.description = description;
        if (showEmployeeSelector && employeeId && employeeId !== (expense.employee_id ?? ""))
          patch.employee_id = employeeId;
        if (Object.keys(patch).length > 0) {
          await expensesApi.updateExpense(expense.id, patch);
        }
        toast({ title: "Succès", description: "Note de frais modifiée." });
        onSuccess();
        onClose();
        return;
      }

      const targetId = showEmployeeSelector ? employeeId : undefined;
      // Justificatif facultatif pendant la reprise des paies : on n'uploade
      // que s'il y en a un.
      let receiptPath: string | null = null;
      if (file) {
        const { path, signedURL } = await expensesApi.getUploadUrl(file.name, targetId);
        await expensesApi.uploadFile(signedURL, file);
        receiptPath = path;
      }

      await expensesApi.createExpense({
        employee_id: targetId,
        date,
        amount: amountTtc,
        vat_rate: resolvedVatRate,
        type,
        description,
        receipt_url: receiptPath,
        filename: file ? file.name : null,
      });

      toast({
        title: "Succès",
        description: showEmployeeSelector
          ? "Note enregistrée (déjà validée). Elle est dans l’onglet Historique."
          : "Note de frais soumise.",
      });
      onSuccess();
      onClose();
    } catch (err) {
      const message =
        axios.isAxiosError(err) && err.response?.data?.detail
          ? String(err.response.data.detail)
          : "Impossible d'envoyer la note de frais. Réessayez ou contactez les RH.";
      setError(message);
      toast({ title: "Erreur", description: message, variant: "destructive" });
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <Dialog open={isOpen} onOpenChange={onClose}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>
            {enEdition
              ? "Modifier la note de frais"
              : showEmployeeSelector
                ? "Nouvelle note de frais"
                : "Nouvelle dépense"}
          </DialogTitle>
          <p className="text-sm text-muted-foreground">
            {enEdition
              ? showEmployeeSelector
                ? "Le statut et le justificatif restent inchangés. Le salarié se change ici s'il y a eu erreur. Le montant saisi est le montant TTC."
                : "Le statut et le justificatif restent inchangés. Le montant saisi est le montant TTC."
              : showEmployeeSelector
                ? "Saisie directe par les RH — enregistrée et validée immédiatement. Le montant saisi est le montant TTC."
                : "Le justificatif (photo ou PDF) est recommandé — facultatif pendant la reprise des paies. Le montant saisi est le montant TTC."}
          </p>
        </DialogHeader>
        <div className="space-y-4 py-4">
          {showEmployeeSelector && (
            <div className="grid gap-2">
              <Label htmlFor="expense-employee">Salarié</Label>
              <Select value={employeeId} onValueChange={setEmployeeId}>
                <SelectTrigger id="expense-employee">
                  <SelectValue placeholder="Sélectionner un salarié..." />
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
          <div className="grid grid-cols-2 gap-4">
            <div className="grid gap-2">
              <Label htmlFor="date">Date</Label>
              <Input id="date" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="amount">Montant TTC (€)</Label>
              <Input
                id="amount"
                type="text"
                inputMode="decimal"
                placeholder="Ex. 12,50"
                value={amount}
                onChange={(e) => setAmount(e.target.value)}
              />
            </div>
          </div>

          <div className="grid gap-2">
            <Label htmlFor="type">Type</Label>
            <Select value={type} onValueChange={(v) => handleTypeChange(v as expensesApi.ExpenseType)}>
              <SelectTrigger id="type">
                <SelectValue placeholder="Sélectionner un type..." />
              </SelectTrigger>
              <SelectContent>
                {expenseTypes.map((t) => (
                  <SelectItem key={t} value={t}>
                    {t}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          <div className="grid gap-2">
            <Label htmlFor="vat-rate">Taux de TVA applicable</Label>
            {isVatExemptExpenseType(type) && (
              <p className="text-xs text-muted-foreground">
                Non soumis à TVA (barème kilométrique) — taux verrouillé à 0 %.
              </p>
            )}
            <Select
              disabled={isVatExemptExpenseType(type)}
              value={String(vatPreset)}
              onValueChange={(v) => {
                if (v === "custom") {
                  setVatPreset("custom");
                  return;
                }
                setVatPreset(Number(v) as VatRatePreset);
                setCustomVatRate("");
              }}
            >
              <SelectTrigger id="vat-rate">
                <SelectValue placeholder="Choisir un taux..." />
              </SelectTrigger>
              <SelectContent>
                {STANDARD_VAT_RATES.map((rate) => (
                  <SelectItem key={rate} value={String(rate)}>
                    {formatVatRateLabel(rate)}
                  </SelectItem>
                ))}
                <SelectItem value="custom">Taux personnalisé</SelectItem>
              </SelectContent>
            </Select>
            {vatPreset === "custom" && (
              <Input
                type="text"
                inputMode="decimal"
                placeholder="Ex. 8,5"
                value={customVatRate}
                onChange={(e) => setCustomVatRate(e.target.value)}
              />
            )}
            {vatPreview && (
              <p className="rounded-md border bg-muted/40 px-3 py-2 text-xs text-muted-foreground tabular-nums">
                HT {vatPreview.amountHt.toLocaleString("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} €
                {" · "}
                TVA {resolvedVatRate != null ? formatVatRateLabel(resolvedVatRate) : "—"}
                {" · "}
                {vatPreview.vatAmount.toLocaleString("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} €
              </p>
            )}
          </div>

          <div className="grid gap-2">
            <Label htmlFor="receipt">
              {enEdition ? "Justificatif (inchangé en modification)" : "Justificatif (facultatif)"}
            </Label>
            <Input
              id="receipt"
              type="file"
              disabled={enEdition}
              accept="image/*,application/pdf,.heic,.heif"
              capture="environment"
              onChange={(e) => setFile(e.target.files ? e.target.files[0] : null)}
            />
            <p className="text-xs text-muted-foreground">PDF ou image (photo sur mobile)</p>
          </div>

          <div className="grid gap-2">
            <Label htmlFor="description">Description (facultatif)</Label>
            <Textarea
              id="description"
              placeholder="Ex: Dîner client M. Dupont"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </div>

          {error && <p className="text-sm text-destructive">{error}</p>}
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={onClose}>
            Annuler
          </Button>
          <Button onClick={handleSubmit} disabled={isLoading}>
            {isLoading && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
            {enEdition ? "Enregistrer les modifications" : showEmployeeSelector ? "Enregistrer" : "Soumettre"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
