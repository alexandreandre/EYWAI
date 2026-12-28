// frontend/src/pages/rh/cse/DelegationHoursTab.tsx
// Compteur des heures de délégation, élu par élu, mois par mois.

import { Fragment, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Progress } from "@/components/ui/progress";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useToast } from "@/components/ui/use-toast";
import {
  deleteDelegationHour,
  deleteDelegationTransfer,
  getDelegationHours,
  getDelegationRegister,
  getDelegationSummary,
  getDelegationTransfers,
  type DelegationSummary,
} from "@/api/cse";
import { getMonthPeriod, jourLocal } from "@/lib/csePeriod";
import { estTitulaire, formatHeures, libelleRole, partPrise } from "@/lib/delegation";
import { formatCseDate } from "@/lib/employeeCseUtils";
import { nomAffiche, trierSalaries } from "@/lib/employeeName";
import { showErrorToast } from "@/lib/errorMessages";
import { useCsePage } from "@/contexts/CsePageContext";
import { ChevronDown, ChevronRight, Clock, Plus, Share2, Trash2 } from "lucide-react";
import { Chargement } from "@/components/Chargement";
import { DelegationHourModal } from "@/components/cse/DelegationHourModal";
import { DelegationConfigCard } from "@/components/cse/DelegationConfigCard";
import { DelegationTransferModal } from "@/components/cse/DelegationTransferModal";
import { cn } from "@/lib/utils";

const MONTH_OPTIONS = Array.from({ length: 12 }, (_, i) => {
  const mois = new Date(2000, i, 1).toLocaleDateString("fr-FR", { month: "long" });
  return { value: String(i), label: mois.charAt(0).toUpperCase() + mois.slice(1) };
});

type ASupprimer = { type: "heures" | "partage"; id: string; phrase: string };

export default function DelegationHoursTab() {
  const { setActiveTab } = useCsePage();
  const now = new Date();
  const [year, setYear] = useState(now.getFullYear());
  const [monthIndex, setMonthIndex] = useState(now.getMonth());
  const [saisiePour, setSaisiePour] = useState<string | null>(null);
  const [partageOuvert, setPartageOuvert] = useState(false);
  const [eluOuvert, setEluOuvert] = useState<string | null>(null);

  const { periodStart, periodEnd, label: moisAffiche } = getMonthPeriod(year, monthIndex);
  const moisEnCours = year === now.getFullYear() && monthIndex === now.getMonth();

  const { data: elus = [], isLoading, isError } = useQuery({
    queryKey: ["cse", "delegation-summary", periodStart, periodEnd],
    queryFn: () => getDelegationSummary(periodStart, periodEnd),
    select: trierSalaries,
  });

  const { data: registre = [] } = useQuery({
    queryKey: ["cse", "delegation-register", year],
    queryFn: () => getDelegationRegister(year),
    select: trierSalaries,
  });

  const annees = [now.getFullYear() - 1, now.getFullYear(), now.getFullYear() + 1];

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-2">
          <Select value={String(monthIndex)} onValueChange={(v) => setMonthIndex(Number(v))}>
            <SelectTrigger className="w-[140px]" aria-label="Mois">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {MONTH_OPTIONS.map((m) => (
                <SelectItem key={m.value} value={m.value}>
                  {m.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select value={String(year)} onValueChange={(v) => setYear(Number(v))}>
            <SelectTrigger className="w-[100px]" aria-label="Année">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {annees.map((y) => (
                <SelectItem key={y} value={String(y)}>
                  {y}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        {elus.length > 0 && (
          <div className="flex flex-wrap gap-2">
            {elus.length > 1 && elus.some((elu) => estTitulaire(elu.role)) && (
              <Button variant="outline" onClick={() => setPartageOuvert(true)}>
                <Share2 className="h-4 w-4 mr-2" />
                Partager des heures
              </Button>
            )}
            <Button onClick={() => setSaisiePour("")}>
              <Plus className="h-4 w-4 mr-2" />
              Saisir des heures
            </Button>
          </div>
        )}
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Clock className="h-5 w-5" />
            Heures de délégation : {moisAffiche}
          </CardTitle>
        </CardHeader>
        <CardContent>
          {isLoading ? (
            <Chargement label="Chargement des heures de délégation…" />
          ) : isError ? (
            <p className="py-8 text-center text-sm text-destructive">
              Impossible de charger les compteurs. Rechargez la page.
            </p>
          ) : elus.length === 0 ? (
            <div className="space-y-3 py-8 text-center">
              <p className="font-medium">Aucun élu en mandat en {moisAffiche.toLowerCase()}</p>
              <p className="mx-auto max-w-md text-sm text-muted-foreground">
                Le compteur s&apos;ouvre tout seul dès qu&apos;un élu est enregistré avec les dates
                de son mandat.
              </p>
              <Button onClick={() => setActiveTab("elected")}>Aller à l&apos;onglet Élus</Button>
            </div>
          ) : (
            <>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="w-8" />
                    <TableHead>Élu</TableHead>
                    <TableHead>Crédit du mois</TableHead>
                    <TableHead>Report</TableHead>
                    <TableHead>Reçu ou donné</TableHead>
                    <TableHead>Disponible</TableHead>
                    <TableHead>Pris</TableHead>
                    <TableHead>Reste</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {elus.map((elu) => (
                    <LigneElu
                      key={elu.employee_id}
                      elu={elu}
                      elus={elus}
                      ouvert={eluOuvert === elu.employee_id}
                      onBasculer={() =>
                        setEluOuvert((id) => (id === elu.employee_id ? null : elu.employee_id))
                      }
                      onSaisir={() => setSaisiePour(elu.employee_id)}
                      year={year}
                      monthIndex={monthIndex}
                    />
                  ))}
                </TableBody>
              </Table>
              <div className="mt-4 space-y-1 text-sm text-muted-foreground">
                <p>
                  <strong className="font-medium text-foreground">Report</strong> : crédit non
                  utilisé des 12 derniers mois du mandat. Il se calcule sur les heures saisies ici :
                  saisissez aussi celles des mois passés.
                </p>
                <p>
                  <strong className="font-medium text-foreground">Disponible</strong> : crédit du
                  mois, report et heures reçues, sans dépasser une fois et demie le crédit d&apos;un
                  titulaire dans le mois.
                </p>
              </div>
            </>
          )}
        </CardContent>
      </Card>

      {registre.some((ligne) => ligne.theoretical_credit > 0 || ligne.consumed > 0) && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">
              Année {year}
              {year === now.getFullYear() ? ", à ce jour" : ""}
            </CardTitle>
          </CardHeader>
          <CardContent>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Élu</TableHead>
                  <TableHead>Crédit</TableHead>
                  <TableHead>Pris</TableHead>
                  <TableHead>dont report</TableHead>
                  <TableHead>Reçu</TableHead>
                  <TableHead>Donné</TableHead>
                  <TableHead>Dépassement</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {registre.map((ligne) => (
                  <TableRow key={ligne.employee_id}>
                    <TableCell className="font-medium">{nomAffiche(ligne)}</TableCell>
                    <TableCell>{formatHeures(ligne.theoretical_credit)}</TableCell>
                    <TableCell>
                      {formatHeures(ligne.consumed)}
                      {(ligne.exceptional ?? 0) > 0 && (
                        <span className="block text-xs text-muted-foreground">
                          et {formatHeures(ligne.exceptional)} en plus du crédit
                        </span>
                      )}
                    </TableCell>
                    <TableCell>{formatHeures(ligne.reported_used)}</TableCell>
                    <TableCell>{formatHeures(ligne.mutualised_received)}</TableCell>
                    <TableCell>{formatHeures(ligne.mutualised_given)}</TableCell>
                    <TableCell className={cn(ligne.overrun > 0 && "font-medium text-red-600")}>
                      {formatHeures(ligne.overrun)}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}

      <DelegationConfigCard />

      {saisiePour !== null && (
        <DelegationHourModal
          open
          onOpenChange={(open) => !open && setSaisiePour(null)}
          elus={elus}
          eluParDefaut={saisiePour || undefined}
          dateParDefaut={moisEnCours ? jourLocal() : periodStart}
        />
      )}
      {partageOuvert && (
        <DelegationTransferModal
          open
          onOpenChange={setPartageOuvert}
          elus={elus}
          year={year}
          monthIndex={monthIndex}
        />
      )}
    </div>
  );
}

function LigneElu({
  elu,
  elus,
  ouvert,
  onBasculer,
  onSaisir,
  year,
  monthIndex,
}: {
  elu: DelegationSummary;
  elus: DelegationSummary[];
  ouvert: boolean;
  onBasculer: () => void;
  onSaisir: () => void;
  year: number;
  monthIndex: number;
}) {
  const recu = elu.transfers_in ?? 0;
  const donne = elu.transfers_out ?? 0;
  const depassement = elu.overrun_hours ?? 0;

  return (
    <Fragment>
      <TableRow className="cursor-pointer hover:bg-muted/50" onClick={onBasculer}>
        <TableCell>
          <button
            type="button"
            aria-expanded={ouvert}
            aria-label={`Voir les heures de ${nomAffiche(elu)}`}
            onClick={(e) => {
              e.stopPropagation();
              onBasculer();
            }}
          >
            {ouvert ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
          </button>
        </TableCell>
        <TableCell>
          <Link
            to={`/employees/${elu.employee_id}`}
            className="font-medium hover:underline"
            onClick={(e) => e.stopPropagation()}
          >
            {nomAffiche(elu)}
          </Link>
          <span className="block text-xs text-muted-foreground">{libelleRole(elu.role)}</span>
        </TableCell>
        <TableCell>
          {formatHeures(elu.credit_base)}
          {(elu.credit_base ?? 0) === 0 && !estTitulaire(elu.role) && (
            <span className="block text-xs text-muted-foreground">
              Seulement les heures reçues d&apos;un titulaire
            </span>
          )}
        </TableCell>
        <TableCell>{formatHeures(elu.reported_available)}</TableCell>
        <TableCell>
          {recu === 0 && donne === 0 && "Aucun"}
          {recu > 0 && <span className="block">+ {formatHeures(recu)}</span>}
          {donne > 0 && <span className="block">− {formatHeures(donne)}</span>}
        </TableCell>
        <TableCell>{formatHeures(elu.available_hours)}</TableCell>
        <TableCell>
          {formatHeures(elu.consumed_hours)}
          {(elu.exceptional_hours ?? 0) > 0 && (
            <span className="block text-xs text-muted-foreground">
              et {formatHeures(elu.exceptional_hours)} en plus du crédit
            </span>
          )}
        </TableCell>
        <TableCell className="min-w-[140px]">
          <span className={cn("font-semibold", depassement > 0 && "text-red-600")}>
            {depassement > 0
              ? `Dépassé de ${formatHeures(depassement)}`
              : formatHeures(elu.remaining_hours)}
          </span>
          <Progress
            value={partPrise(elu)}
            className={cn("mt-1 h-1.5", depassement > 0 && "[&>div]:bg-destructive")}
          />
        </TableCell>
      </TableRow>
      {ouvert && (
        <TableRow className="bg-muted/30 hover:bg-muted/30">
          <TableCell colSpan={8} className="py-3">
            <DetailElu
              elu={elu}
              elus={elus}
              onSaisir={onSaisir}
              year={year}
              monthIndex={monthIndex}
            />
          </TableCell>
        </TableRow>
      )}
    </Fragment>
  );
}

function DetailElu({
  elu,
  elus,
  onSaisir,
  year,
  monthIndex,
}: {
  elu: DelegationSummary;
  elus: DelegationSummary[];
  onSaisir: () => void;
  year: number;
  monthIndex: number;
}) {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const { periodStart, periodEnd } = getMonthPeriod(year, monthIndex);
  const [aSupprimer, setASupprimer] = useState<ASupprimer | null>(null);

  const { data: heures = [], isLoading } = useQuery({
    queryKey: ["cse", "delegation-hours", elu.employee_id, periodStart, periodEnd],
    queryFn: () => getDelegationHours(elu.employee_id, periodStart, periodEnd),
  });
  const { data: partages = [] } = useQuery({
    queryKey: ["cse", "delegation-transfers", year, monthIndex + 1],
    queryFn: () => getDelegationTransfers(year, monthIndex + 1),
  });

  const suppression = useMutation({
    mutationFn: ({ type, id }: ASupprimer) =>
      type === "heures" ? deleteDelegationHour(id) : deleteDelegationTransfer(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["cse"] });
      toast({ title: "Ligne supprimée", description: "Le compteur est à jour." });
      setASupprimer(null);
    },
    onError: (error: unknown) => showErrorToast(error, { title: "Ligne non supprimée" }),
  });

  const nomDe = (id: string) => {
    const autre = elus.find((e) => e.employee_id === id);
    return autre ? nomAffiche(autre) : "un autre élu";
  };

  const lignes = [
    ...partages
      .filter((p) => [p.from_employee_id, p.to_employee_id].includes(elu.employee_id))
      .map((p) => ({
        type: "partage" as const,
        id: p.id,
        quand: "",
        quoi:
          p.to_employee_id === elu.employee_id
            ? `${formatHeures(p.hours)} reçues de ${nomDe(p.from_employee_id)}`
            : `${formatHeures(p.hours)} données à ${nomDe(p.to_employee_id)}`,
        precision: p.employer_notified_at
          ? `Employeur informé le ${formatCseDate(p.employer_notified_at)}`
          : "Date d'information de l'employeur non saisie",
        enPlus: false,
      })),
    ...heures.map((h) => ({
      type: "heures" as const,
      id: h.id,
      quand: formatCseDate(h.date),
      quoi: `${formatHeures(h.duration_hours)} prises`,
      precision: h.reason,
      enPlus: h.source === "exceptionnelle",
    })),
  ];

  if (isLoading) return <Chargement label="Chargement des heures…" />;

  return (
    <div className="mx-auto max-w-2xl space-y-3 text-sm">
      {lignes.length === 0 ? (
        <p className="text-center text-muted-foreground">Aucune heure saisie ce mois-ci.</p>
      ) : (
        <ul className="divide-y">
          {lignes.map((ligne) => (
            <li key={`${ligne.type}-${ligne.id}`} className="flex items-center gap-3 py-2">
              <span className="w-24 shrink-0 text-muted-foreground">{ligne.quand}</span>
              <span className="flex-1">
                <span className="font-medium">{ligne.quoi}</span>
                {ligne.enPlus && (
                  <Badge variant="secondary" className="ml-2 text-xs">
                    En plus du crédit
                  </Badge>
                )}
                {ligne.precision && (
                  <span className="block text-muted-foreground">{ligne.precision}</span>
                )}
              </span>
              <Button
                variant="ghost"
                size="sm"
                aria-label={`Supprimer : ${ligne.quand} ${ligne.quoi}`.replace("  ", " ")}
                onClick={() =>
                  setASupprimer({
                    type: ligne.type,
                    id: ligne.id,
                    phrase: [ligne.quand, ligne.quoi].filter(Boolean).join(" : "),
                  })
                }
              >
                <Trash2 className="h-4 w-4" />
              </Button>
            </li>
          ))}
        </ul>
      )}
      <div className="text-center">
        <Button variant="outline" size="sm" onClick={onSaisir}>
          <Plus className="h-4 w-4 mr-2" />
          Saisir des heures pour cet élu
        </Button>
      </div>

      <AlertDialog open={!!aSupprimer} onOpenChange={(open) => !open && setASupprimer(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Supprimer cette ligne ?</AlertDialogTitle>
            <AlertDialogDescription>
              {aSupprimer?.phrase}. Le compteur sera recalculé.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Annuler</AlertDialogCancel>
            <AlertDialogAction
              disabled={suppression.isPending}
              onClick={() => aSupprimer && suppression.mutate(aSupprimer)}
            >
              Supprimer
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
