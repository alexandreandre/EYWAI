// frontend/src/components/cse/DelegationHourModal.tsx
// Saisie d'heures de délégation : la RH choisit l'élu, l'élu saisit les siennes.

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useToast } from "@/components/ui/use-toast";
import {
  createDelegationHour,
  getDelegationCredit,
  type DelegationHourCreate,
  type DelegationSummary,
} from "@/api/cse";
import { getMonthPeriod, jourLocal } from "@/lib/csePeriod";
import { effetDeLaSaisie, formatHeures } from "@/lib/delegation";
import { nomAffiche } from "@/lib/employeeName";
import { lireHeures } from "@/lib/nombreSaisi";
import { showErrorToast } from "@/lib/errorMessages";
import { Loader2 } from "lucide-react";

type Elu = Pick<DelegationSummary, "employee_id" | "first_name" | "last_name" | "nom_usage">;

interface DelegationHourModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Côté RH : les élus parmi lesquels choisir. Absent côté élu. */
  elus?: Elu[];
  eluParDefaut?: string;
  dateParDefaut?: string;
}

export function DelegationHourModal({
  open,
  onOpenChange,
  elus,
  eluParDefaut,
  dateParDefaut,
}: DelegationHourModalProps) {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [employeeId, setEmployeeId] = useState(
    eluParDefaut ?? (elus?.length === 1 ? elus[0].employee_id : ""),
  );
  const [date, setDate] = useState(dateParDefaut ?? jourLocal());
  const [durationHours, setDurationHours] = useState("");
  const [reason, setReason] = useState("");
  const [enPlusDuCredit, setEnPlusDuCredit] = useState(false);

  const annee = Number(date.slice(0, 4));
  const mois = Number(date.slice(5, 7));
  const dateLisible = /^\d{4}-\d{2}-\d{2}$/.test(date) && annee >= 2000;
  const eluConnu = !elus || !!employeeId;

  const { data: credit } = useQuery({
    queryKey: ["cse", "delegation-credit", employeeId || "moi", annee, mois],
    queryFn: () => getDelegationCredit(annee, mois, employeeId || undefined),
    enabled: open && dateLisible && eluConnu,
  });

  const heures = lireHeures(durationHours) ?? 0;
  const heuresValides = heures > 0;
  const effet = credit
    ? effetDeLaSaisie(credit, heuresValides ? heures : 0, enPlusDuCredit)
    : null;

  const createMutation = useMutation({
    mutationFn: (data: DelegationHourCreate) => createDelegationHour(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["cse"] });
      toast({ title: "Heures enregistrées", description: "Le compteur est à jour." });
      onOpenChange(false);
    },
    onError: (error: unknown) => showErrorToast(error, { title: "Heures non enregistrées" }),
  });

  const manque = !eluConnu
    ? "Choisissez l'élu."
    : !dateLisible
      ? "Indiquez la date."
      : !heuresValides
        ? durationHours.trim()
          ? "Écrivez les heures ainsi : 2,5 ou 2h30."
          : "Indiquez le nombre d'heures."
        : heures > 24
          ? "Une journée n'a que 24 heures. Saisissez une ligne par jour."
          : null;

  const handleSubmit = () => {
    if (manque) return;
    createMutation.mutate({
      employee_id: employeeId || undefined,
      date,
      duration_hours: heures,
      reason: reason.trim(),
      source: enPlusDuCredit ? "exceptionnelle" : "propre",
    });
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Saisir des heures de délégation</DialogTitle>
          <DialogDescription>
            Le temps des réunions du CSE avec l&apos;employeur ne se saisit pas ici : il n&apos;est
            pas retiré du crédit.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          {elus && (
            <div>
              <Label htmlFor="delegation-elu">Élu</Label>
              <Select value={employeeId} onValueChange={setEmployeeId}>
                <SelectTrigger id="delegation-elu">
                  <SelectValue placeholder="Choisir un élu" />
                </SelectTrigger>
                <SelectContent>
                  {elus.map((elu) => (
                    <SelectItem key={elu.employee_id} value={elu.employee_id}>
                      {nomAffiche(elu)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          )}
          <div className="grid grid-cols-2 gap-4">
            <div>
              <Label htmlFor="delegation-date">Date</Label>
              <Input
                id="delegation-date"
                type="date"
                value={date}
                onChange={(e) => setDate(e.target.value)}
              />
            </div>
            <div>
              <Label htmlFor="delegation-duree">Nombre d&apos;heures</Label>
              <Input
                id="delegation-duree"
                value={durationHours}
                onChange={(e) => setDurationHours(e.target.value)}
                placeholder="Ex. : 2,5 ou 2h30"
              />
            </div>
          </div>
          <div>
            <Label htmlFor="delegation-precision">Précision (facultatif)</Label>
            <Textarea
              id="delegation-precision"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              rows={2}
            />
          </div>
          <div className="flex items-start gap-2">
            <Checkbox
              id="delegation-en-plus"
              checked={enPlusDuCredit}
              onCheckedChange={(coche) => setEnPlusDuCredit(coche === true)}
              className="mt-0.5"
            />
            <Label htmlFor="delegation-en-plus" className="font-normal leading-snug">
              Circonstances exceptionnelles : ces heures s&apos;ajoutent au crédit et ne sont pas
              retirées du compteur.
            </Label>
          </div>
          {credit && effet && (
            <p
              className={
                effet.depassement > 0
                  ? "rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900"
                  : "rounded-md border bg-muted/40 px-3 py-2 text-sm"
              }
              role="status"
            >
              {getMonthPeriod(annee, mois - 1).label} : {formatHeures(credit.available_hours)}{" "}
              disponibles, {formatHeures(credit.consumed_hours)} déjà prises.{" "}
              {effet.depassement > 0
                ? heuresValides
                  ? `Avec cette saisie, le crédit est dépassé de ${formatHeures(effet.depassement)}. Vous pouvez quand même l'enregistrer.`
                  : `Le crédit est déjà dépassé de ${formatHeures(effet.depassement)}.`
                : heuresValides
                  ? `Après cette saisie, il reste ${formatHeures(effet.reste)}.`
                  : `Il reste ${formatHeures(effet.reste)}.`}
            </p>
          )}
        </div>
        <DialogFooter className="items-center gap-2">
          {manque && <span className="text-sm text-muted-foreground sm:mr-auto">{manque}</span>}
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Annuler
          </Button>
          <Button onClick={handleSubmit} disabled={!!manque || createMutation.isPending}>
            {createMutation.isPending && <Loader2 className="h-4 w-4 mr-2 animate-spin" />}
            Enregistrer
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
