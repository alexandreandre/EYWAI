// Composant pour l'onglet Primes (contenu actuel de Saisies.tsx)
import { useConfirmation } from '@/hooks/useConfirmation';
import { libelleMontantSaisie, montantAEditer, montantAEnvoyer } from './sensSaisie';
import { useState, useEffect, useCallback } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { actionRecalculerMaintenant } from './actionRecalculerMaintenant';
import { useActiveCompanyId } from '@/hooks/queries/useCompanyId';
import { invaliderApresSaisie } from '@/features/payroll/utils/invalidationsBulletin';
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { useToast } from "@/components/ui/use-toast";
import { Loader2, PlusCircle, Sparkles, Trash2 } from "lucide-react";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

import { log } from '@/lib/logger';
import { SaisieModal } from "@/components/SaisieModal";
import * as saisiesApi from '@/api/saisies';
import {
  generatePayrollVariables,
  getJoursSansHeureDArrivee,
  listPayrollVariableRules,
  type PayrollVariableRule,
} from '@/api/payrollVariables';
import {
  cleDuMois,
  compterJoursReels,
  etatInitialDesJours,
  lignesParSalarie,
  montantPourLeNombre,
  recevoirJours,
  texteDeLEncadre,
  type EtatDesJours,
} from './joursSansArrivee';
import { libelleNombreDePaniers, lireNombreDePaniers, nombreDePaniersModifiable } from './panierSaisie';
import { libelleJoursRachetes } from './rachatDeJours';
import { FiltresPrimes } from './FiltresPrimes';
import {
  filtrerSaisies,
  messageAucuneSaisieFiltree,
  salarieDuMois,
  salariesDesSaisies,
  texteDuFiltre,
  typesDesSaisies,
} from './filtrageDesPrimes';
import apiClient from '@/api/apiClient';
import { getPlanningSettings } from '@/api/planning';
import { queryKeys } from '@/lib/queryKeys';
import { useAuth } from '@/contexts/AuthContext';
import { isPayrollFocusActive } from '@/lib/payrollFocus';
import { accord, pluriel } from '@/lib/pluriel';
import {
  LIBELLE_SOUMISE_COTISATIONS,
  LIBELLE_SOUMISE_IMPOT,
  heuresDeclareesDeLaSaisie,
  messageAucuneSaisie,
  messageBulletinsARecalculer,
  sousTitreSaisies,
} from './libellesSaisie';
import { trierSalaries, displayNamePrenomNom } from '@/lib/employeeName';

// --- Types & Interfaces ---
interface Employee { id: string; first_name: string; last_name: string; nom_usage?: string | null; job_title: string; }
type MonthlyInput = saisiesApi.MonthlyInput;
type MonthlyInputCreate = saisiesApi.MonthlyInputCreate;

interface PrimesTabProps {
  selectedYear: number;
  selectedMonth: number;
  onYearChange: (year: number) => void;
  onMonthChange: (month: number) => void;
  /** Salarié sur lequel arriver filtré (lien « Corriger la variable » d'un bulletin). */
  focusEmployeeId?: string;
  onClearFocusEmployee?: () => void;
  /** Choisir un salarié dans le filtre de la liste : le même filtre que l'adresse (?employee=). */
  onFocusEmployee?: (employeeId: string) => void;
}

export function PrimesTab({
  selectedYear,
  selectedMonth,
  onYearChange,
  onMonthChange,
  focusEmployeeId,
  onClearFocusEmployee,
  onFocusEmployee,
}: PrimesTabProps) {
  const { toast } = useToast();
  const navigate = useNavigate();
  const { demander, fenetre } = useConfirmation();
  const queryClient = useQueryClient();
  const companyIdActif = useActiveCompanyId();
  const apresSaisie = () => void invaliderApresSaisie(queryClient, companyIdActif);
  const { user } = useAuth();
  const payrollFocus = isPayrollFocusActive(user);
  const [modalOpen, setModalOpen] = useState(false);
  const [monthlyInputs, setMonthlyInputs] = useState<MonthlyInput[]>([]);
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [isGenerating, setIsGenerating] = useState(false);
  // Jours travaillés sans heure d'arrivée, relus au calendrier (L19, 27/11) ;
  // null tant qu'ils ne sont pas lus, « erreur » si la lecture a échoué.
  // Relue au changement de mois et après « Générer », pas après chaque saisie ;
  // une réponse d'un autre mois est ignorée (relecture du 27/11).
  const [joursSansArrivee, setJoursSansArrivee] = useState<EtatDesJours>(() =>
    etatInitialDesJours(selectedYear, selectedMonth),
  );
  const [relectureDesJours, setRelectureDesJours] = useState(0);
  // Les règles de variables : le montant d'un panier généré suit son nombre.
  const [regles, setRegles] = useState<PayrollVariableRule[]>([]);
  // « Préparer les variables avant le bulletin » : coupé (ou illisible), le
  // bulletin n'écrit aucune prime automatique et la liste vide ne le promet pas.
  const { data: reglagesPlanning } = useQuery({
    queryKey: queryKeys.planningSettings(companyIdActif),
    queryFn: getPlanningSettings,
    enabled: Boolean(companyIdActif),
  });
  const primesAuBulletin = Boolean(reglagesPlanning?.auto_generate_payroll_variables_before_payslip);

  // Helper pour générer les listes des sélecteurs
  const yearOptions = Array.from({ length: 5 }, (_, i) => new Date().getFullYear() - 2 + i);
  const monthOptions = [
    { value: 1, label: "Janvier" }, { value: 2, label: "Février" },
    { value: 3, label: "Mars" }, { value: 4, label: "Avril" },
    { value: 5, label: "Mai" }, { value: 6, label: "Juin" },
    { value: 7, label: "Juillet" }, { value: 8, label: "Août" },
    { value: 9, label: "Septembre" }, { value: 10, label: "Octobre" },
    { value: 11, label: "Novembre" }, { value: 12, label: "Décembre" },
  ];

  // Utilisation de useCallback pour la stabilité
  const fetchData = useCallback(async () => {
    setIsLoading(true);
    try {
      const [inputsRes, employeesRes] = await Promise.all([
        saisiesApi.getAllMonthlyInputs(selectedYear, selectedMonth), 
        apiClient.get<Employee[]>('/api/employees')
      ]);
      setMonthlyInputs(inputsRes.data);
      setEmployees(trierSalaries(employeesRes.data));

    } catch (error) {
      log.error(error);
      toast({ title: "Erreur", description: "Impossible de charger les données.", variant: "destructive" });
    } finally {
      setIsLoading(false);
    }
  }, [selectedYear, selectedMonth, toast]); 

  useEffect(() => { 
    fetchData(); 
  }, [fetchData]);

  useEffect(() => {
    const cle = cleDuMois(selectedYear, selectedMonth);
    setJoursSansArrivee(etatInitialDesJours(selectedYear, selectedMonth));
    getJoursSansHeureDArrivee(selectedYear, selectedMonth)
      .then((jours) => setJoursSansArrivee((courant) => recevoirJours(courant, cle, jours)))
      .catch((erreur) => {
        log.error(erreur);
        setJoursSansArrivee((courant) => recevoirJours(courant, cle, 'erreur'));
      });
  }, [selectedYear, selectedMonth, relectureDesJours]);

  useEffect(() => {
    listPayrollVariableRules()
      .then(setRegles)
      .catch((erreur) => log.error(erreur));
  }, []);

  // « Le bulletin d'octobre 2026 de … est à recalculer » : seulement s'il existe.
  const phraseARecalculer = (cibles: saisiesApi.BulletinsARecalculer['bulletins_a_recalculer']) =>
    messageBulletinsARecalculer(cibles, (id) => {
      const emp = employees.find((e) => e.id === id);
      return emp ? displayNamePrenomNom(emp) : 'ce salarié';
    });

  const handleSaveSaisie = async (payloadsFromModal: MonthlyInputCreate[]) => {
    try {
      // On s'assure que chaque saisie envoyée utilise le mois et l'année
      // sélectionnés sur la page, peu importe ce que le modal a pu générer.
      const correctedPayloads = payloadsFromModal.map(payload => ({
        ...payload,
        year: selectedYear,
        month: selectedMonth,
      }));

      const reponse = await saisiesApi.createMonthlyInputs(correctedPayloads);
      
      toast({
        title: "Succès",
        description: [
          `${pluriel(correctedPayloads.length, 'saisie')} ${accord(correctedPayloads.length, 'ajoutée')} avec succès.`,
          phraseARecalculer(reponse.data?.bulletins_a_recalculer),
        ].filter(Boolean).join(' '),
        action: actionRecalculerMaintenant(reponse.data?.bulletins_a_recalculer, navigate),
      });
      fetchData();
      apresSaisie();
      setModalOpen(false);
    } catch (error) {
      toast({ title: "Erreur", description: "Échec de l'ajout de la saisie.", variant: "destructive" });
    }
  };

  const handleDelete = async (id: string) => {
    const confirme = await demander({
      titre: 'Supprimer cette saisie ?',
      description: 'Elle est retirée des variables du mois.',
      confirmer: 'Supprimer',
      destructif: true,
    });
    if (!confirme) return;
    try {
      const reponse = await saisiesApi.deleteMonthlyInput(id);
      const aRecalculer = phraseARecalculer(reponse.data?.bulletins_a_recalculer);
      const action = actionRecalculerMaintenant(reponse.data?.bulletins_a_recalculer, navigate);
      toast(
        reponse.data?.retiree
          ? {
              title: "Prime automatique retirée",
              description: [
                "Elle reste à 0 € pour que la préparation du mois ne la recrée pas.",
                aRecalculer ?? "Recalculez le bulletin.",
              ].join(' '),
              action,
            }
          : {
              title: "Supprimée",
              description: ["La saisie a été supprimée.", aRecalculer].filter(Boolean).join(' '),
              action,
            },
      );
      fetchData();
      apresSaisie();
    } catch (error) {
      toast({ title: "Erreur", description: "Impossible de supprimer la saisie.", variant: "destructive" });
    }
  };

  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingAmount, setEditingAmount] = useState<string>("");
  const [editingNombreId, setEditingNombreId] = useState<string | null>(null);
  const [editingNombre, setEditingNombre] = useState<string>("");

  // Le nombre de paniers se corrige comme le montant : la part réintégrée se
  // calcule sur lui (L19, 27/11).
  const handleSaveNombre = async (id: string) => {
    const nombre = lireNombreDePaniers(editingNombre);
    if (nombre == null) {
      toast({ title: "Nombre de paniers invalide", description: "Indiquez un nombre supérieur à zéro.", variant: "destructive" });
      return;
    }
    try {
      // Le montant suit le nombre (nombre × montant de la règle, ou prix d'un
      // panier de la saisie) : l'écran l'a montré avant l'enregistrement.
      const saisie = monthlyInputs.find((m) => m.id === id);
      const montant = saisie ? montantPourLeNombre(saisie, nombre, regles) : null;
      const reponse = await saisiesApi.updateMonthlyInput(
        id,
        montant != null ? { payroll_quantity: nombre, amount: montant } : { payroll_quantity: nombre },
      );
      toast({
        title: montant != null ? "Nombre et montant mis à jour" : "Nombre de paniers mis à jour",
        description: [
          "Elle ne sera plus écrasée par la préparation du mois.",
          phraseARecalculer(reponse.data?.bulletins_a_recalculer),
        ].filter(Boolean).join(' '),
        action: actionRecalculerMaintenant(reponse.data?.bulletins_a_recalculer, navigate),
      });
      setEditingNombreId(null);
      fetchData();
      apresSaisie();
    } catch (error) {
      log.error(error);
      toast({ title: "Erreur", description: "Impossible de corriger le nombre de paniers.", variant: "destructive" });
    }
  };

  const handleSaveAmount = async (id: string) => {
    const parsed = Number(editingAmount.replace(",", "."));
    if (Number.isNaN(parsed)) {
      toast({ title: "Montant invalide", variant: "destructive" });
      return;
    }
    try {
      const ancien = monthlyInputs.find((m) => m.id === id)?.amount ?? 0;
      const reponse = await saisiesApi.updateMonthlyInput(id, { amount: montantAEnvoyer(ancien, parsed) });
      toast({
        title: "Saisie corrigée",
        description: [
          "Elle ne sera plus écrasée par la préparation du mois.",
          phraseARecalculer(reponse.data?.bulletins_a_recalculer),
        ].filter(Boolean).join(' '),
        action: actionRecalculerMaintenant(reponse.data?.bulletins_a_recalculer, navigate),
      });
      setEditingId(null);
      fetchData();
      apresSaisie();
    } catch (error) {
      log.error(error);
      toast({
        title: "Erreur",
        description: "Impossible de corriger la saisie.",
        variant: "destructive",
      });
    }
  };

  const handleGenerateVariables = async () => {
    setIsGenerating(true);
    try {
      const result = await generatePayrollVariables(selectedYear, selectedMonth, false);
      toast({
        title: "Variables générées",
        description: `${pluriel(result.written_count, 'saisie')} ${accord(result.written_count, 'créée')} pour ${monthOptions[selectedMonth - 1]?.label} ${selectedYear}.`,
      });
      fetchData();
      setRelectureDesJours((n) => n + 1);
    } catch (error) {
      log.error(error);
      toast({
        title: "Erreur",
        description: "Impossible de générer les variables du mois.",
        variant: "destructive",
      });
    } finally {
      setIsGenerating(false);
    }
  };

  // Arrivée depuis un bulletin, ou salarié cherché dans le filtre (04/12/2026) : on
  // n'affiche que ses saisies ; le type de prime affine encore la liste.
  const [typeFiltre, setTypeFiltre] = useState<string | null>(null);
  const saisiesAffichees = filtrerSaisies(monthlyInputs, { salarieId: focusEmployeeId, type: typeFiltre });
  const salarieFocus = focusEmployeeId
    ? employees.find((e) => e.id === focusEmployeeId)
    : undefined;
  const salariesDuMois = salariesDesSaisies(monthlyInputs, employees);
  // Le salarié de l'adresse reste choisissable même sans saisie ce mois-ci.
  if (focusEmployeeId && !salariesDuMois.some((s) => s.id === focusEmployeeId) && salarieFocus) {
    salariesDuMois.unshift(salarieDuMois(salarieFocus.id, salarieFocus, 0));
  }
  const typesDuMois = typesDesSaisies(
    focusEmployeeId ? monthlyInputs.filter((m) => m.employee_id === focusEmployeeId) : monthlyInputs,
  );
  const filtreActif = Boolean(focusEmployeeId || typeFiltre);

  return (
    <div className="space-y-6">
      {fenetre}
      {/* Sélecteurs de date */}
      <div className="flex flex-col md:flex-row justify-between md:items-start gap-4">
        <div>
          <p className="text-muted-foreground">
            Éléments variables pour {new Date(selectedYear, selectedMonth - 1).toLocaleString('fr-FR', { month: 'long', year: 'numeric' })}
          </p>
          
          <div className="flex items-center gap-2 mt-4">
            <Select
              value={String(selectedMonth)}
              onValueChange={(val) => onMonthChange(Number(val))}
            >
              <SelectTrigger className="w-[180px]">
                <SelectValue placeholder="Mois" />
              </SelectTrigger>
              <SelectContent>
                {monthOptions.map(opt => (
                  <SelectItem key={opt.value} value={String(opt.value)}>
                    {opt.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Select
              value={String(selectedYear)}
              onValueChange={(val) => onYearChange(Number(val))}
            >
              <SelectTrigger className="w-[120px]">
                <SelectValue placeholder="Année" />
              </SelectTrigger>
              <SelectContent>
                {yearOptions.map(year => (
                  <SelectItem key={year} value={String(year)}>
                    {year}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </div>
        
        <div className="flex flex-col sm:flex-row gap-2 w-full md:w-auto">
          {!payrollFocus && (
            <Button
              variant="outline"
              onClick={handleGenerateVariables}
              disabled={isGenerating}
              className="w-full md:w-auto"
            >
              {isGenerating ? (
                <Loader2 className="mr-2 h-4 w-4 animate-spin" />
              ) : (
                <Sparkles className="mr-2 h-4 w-4" />
              )}
              Préparer variables du mois
            </Button>
          )}
          <Button onClick={() => setModalOpen(true)} className="w-full md:w-auto">
            <PlusCircle className="mr-2 h-4 w-4" /> Nouvelle saisie
          </Button>
        </div>
      </div>

      {focusEmployeeId && (
        <div
          data-testid="filtre-salarie-primes"
          className="flex flex-wrap items-center justify-between gap-2 rounded-md border bg-muted/40 px-4 py-3 text-sm"
        >
          <span>
            Filtré sur{' '}
            <strong>
              {salarieFocus
                ? displayNamePrenomNom(salarieFocus)
                : 'le salarié du bulletin'}
            </strong>
            .
          </span>
          {onClearFocusEmployee && (
            <Button variant="ghost" size="sm" onClick={onClearFocusEmployee}>
              Voir tout le mois
            </Button>
          )}
        </div>
      )}

      <Card>
        <CardHeader>
          <CardTitle>Saisies enregistrées</CardTitle>
          <CardDescription>
            {sousTitreSaisies(selectedYear, selectedMonth, Boolean(focusEmployeeId))}
          </CardDescription>
          {monthlyInputs.length > 0 || focusEmployeeId ? (
            <div className="space-y-1 pt-2">
              <FiltresPrimes
                salaries={salariesDuMois}
                types={typesDuMois}
                salarieId={focusEmployeeId ?? null}
                type={typeFiltre}
                onSalarie={(id) => (id ? onFocusEmployee?.(id) : onClearFocusEmployee?.())}
                onType={setTypeFiltre}
              />
              {texteDuFiltre(saisiesAffichees.length, monthlyInputs.length) && (
                <p className="text-xs text-muted-foreground" data-testid="filtre-primes-compte">
                  {texteDuFiltre(saisiesAffichees.length, monthlyInputs.length)}
                </p>
              )}
            </div>
          ) : null}
        </CardHeader>
        <CardContent>
          {isLoading ? (
            <div className="flex justify-center items-center h-48"><Loader2 className="h-8 w-8 animate-spin" /></div>
          ) : (
            <>
            {texteDeLEncadre(joursSansArrivee) && (
              <p className="mb-3 rounded border border-amber-200 bg-amber-50 p-2 text-sm text-amber-900" data-testid="jours-sans-arrivee-etat">
                {texteDeLEncadre(joursSansArrivee)}
              </p>
            )}
            {Array.isArray(joursSansArrivee.etat) && (() => {
              const lignes = joursSansArrivee.etat.filter((j) => !focusEmployeeId || j.employee_id === focusEmployeeId);
              if (lignes.length === 0) return null;
              const jours = compterJoursReels(lignes);
              return (
                <div className="mb-3 rounded border border-amber-200 bg-amber-50 p-2 text-sm text-amber-900" data-testid="jours-sans-arrivee">
                  <p className="font-medium">À vérifier : {pluriel(jours, 'jour travaillé', 'jours travaillés')} sans heure d'arrivée</p>
                  <ul className="list-disc pl-5">
                    {lignesParSalarie(lignes).map((l) => {
                      const emp = employees.find((e) => e.id === l.employee_id);
                      const nom = emp ? displayNamePrenomNom(emp) : [l.first_name, l.last_name].filter(Boolean).join(' ');
                      return (
                        <li key={l.employee_id}>
                          {nom} — {l.phrase}
                        </li>
                      );
                    })}
                  </ul>
                </div>
              );
            })()}
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Employé</TableHead>
                  <TableHead>Nom</TableHead>
                  <TableHead>Montant</TableHead>
                  <TableHead>{LIBELLE_SOUMISE_COTISATIONS}</TableHead>
                  <TableHead>{LIBELLE_SOUMISE_IMPOT}</TableHead>
                  <TableHead className="text-right">Actions</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {saisiesAffichees.length > 0 ? (
                  saisiesAffichees.map((input) => {
                    const emp = employees.find(e => e.id === input.employee_id);
                    const heuresCorrigees = heuresDeclareesDeLaSaisie(input);
                    return (
                      <TableRow key={input.id}>
                        <TableCell>{emp ? displayNamePrenomNom(emp) : "Inconnu"}</TableCell>
                        <TableCell className="font-medium">{heuresCorrigees ? heuresCorrigees.libelle : input.name}</TableCell>
                        <TableCell>
                          {heuresCorrigees ? (
                            <span title="À corriger depuis l’onglet « Corriger » du bulletin">{heuresCorrigees.quantite}</span>
                          ) : editingId === input.id ? (
                            <div className="flex items-center gap-2">
                              <Input
                                className="h-8 w-28"
                                value={editingAmount}
                                autoFocus
                                onChange={(e) => setEditingAmount(e.target.value)}
                                onKeyDown={(e) => {
                                  if (e.key === "Enter") handleSaveAmount(input.id);
                                  if (e.key === "Escape") setEditingId(null);
                                }}
                              />
                              <Button size="sm" onClick={() => handleSaveAmount(input.id)}>
                                OK
                              </Button>
                            </div>
                          ) : (
                            <button
                              type="button"
                              className="underline decoration-dotted underline-offset-4"
                              title="Cliquer pour corriger le montant"
                              onClick={() => {
                                setEditingId(input.id);
                                setEditingAmount(montantAEditer(input.amount));
                              }}
                            >
                              {new Intl.NumberFormat('fr-FR', { style: 'currency', currency: 'EUR' }).format(input.amount)}
                            </button>
                          )}
                          {!heuresCorrigees && nombreDePaniersModifiable(input) && (
                            editingNombreId === input.id ? (
                              <div className="mt-1 flex items-center gap-2">
                                <Input
                                  className="h-8 w-20"
                                  aria-label="Nombre de paniers"
                                  value={editingNombre}
                                  autoFocus
                                  onChange={(e) => setEditingNombre(e.target.value)}
                                  onKeyDown={(e) => {
                                    if (e.key === "Enter") handleSaveNombre(input.id);
                                    if (e.key === "Escape") setEditingNombreId(null);
                                  }}
                                />
                                {(() => {
                                  const nombre = lireNombreDePaniers(editingNombre);
                                  const montant = nombre != null ? montantPourLeNombre(input, nombre, regles) : null;
                                  return montant != null ? (
                                    <span className="text-xs text-muted-foreground" data-testid="montant-du-nombre">
                                      montant : {new Intl.NumberFormat('fr-FR', { style: 'currency', currency: 'EUR' }).format(montant)}
                                    </span>
                                  ) : null;
                                })()}
                                <Button size="sm" onClick={() => handleSaveNombre(input.id)}>
                                  OK
                                </Button>
                              </div>
                            ) : (
                              <button
                                type="button"
                                className="mt-1 block text-xs text-muted-foreground underline decoration-dotted underline-offset-4"
                                title="Cliquer pour corriger le nombre de paniers"
                                data-testid="nombre-de-paniers"
                                onClick={() => {
                                  setEditingNombreId(input.id);
                                  setEditingNombre(input.payroll_quantity != null ? String(input.payroll_quantity).replace('.', ',') : '');
                                }}
                              >
                                {libelleNombreDePaniers(input.payroll_quantity)}
                              </button>
                            )
                          )}
                          {libelleJoursRachetes(input) && (
                            <span className="mt-1 block text-xs text-muted-foreground">{libelleJoursRachetes(input)}</span>
                          )}
                          {editingId !== input.id && libelleMontantSaisie(input.amount, !!input.sur_le_net) && (
                            <Badge variant="outline" className="ml-2">
                              {libelleMontantSaisie(input.amount, !!input.sur_le_net)}
                            </Badge>
                          )}
                        </TableCell>
                        <TableCell>
                          {heuresCorrigees ? '—' : (
                            <Badge variant={input.sur_le_net ? "outline" : input.is_socially_taxed ? "default" : "secondary"}>
                              {input.sur_le_net ? 'Sur le net' : input.is_socially_taxed ? 'Oui' : 'Non'}
                            </Badge>
                          )}
                        </TableCell>
                        <TableCell>
                          {heuresCorrigees ? '—' : (
                            <Badge variant={input.is_taxable ? "default" : "secondary"}>
                              {input.is_taxable ? 'Oui' : 'Non'}
                            </Badge>
                          )}
                        </TableCell>
                        <TableCell className="text-right">
                          <Button variant="ghost" size="icon" onClick={() => handleDelete(input.id)} title="Supprimer">
                            <Trash2 className="h-4 w-4" />
                          </Button>
                        </TableCell>
                      </TableRow>
                    );
                  })
                ) : (
                  <TableRow>
                    <TableCell colSpan={6} className="text-center h-24">
                      {filtreActif
                        ? messageAucuneSaisieFiltree({
                            salarie: salarieFocus ? displayNamePrenomNom(salarieFocus) : null,
                            type: typeFiltre,
                          })
                        : messageAucuneSaisie(selectedYear, selectedMonth, regles, {
                            auBulletin: primesAuBulletin,
                            boutonPreparer: !payrollFocus,
                          })}
                    </TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
            </>
          )}
        </CardContent>
      </Card>
      
      <SaisieModal 
        isOpen={modalOpen}
        onClose={() => setModalOpen(false)}
        onSave={handleSaveSaisie}
        employees={employees}
        year={selectedYear}
        month={selectedMonth}
      />
    </div>
  );
}
