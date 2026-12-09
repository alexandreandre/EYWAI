import { useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import {
  addContractPeriod,
  deleteContractPeriod,
  listContractPeriods,
  type ContractPeriod,
  type GesteContratResult,
  type NewContractResult,
} from '@/api/contractPeriods';
import { CreateExitDialog } from '@/components/exits/CreateExitDialog';
import { NouveauContratDialog } from '@/components/employee-detail/NouveauContratDialog';
import { PasserEnCdiDialog } from '@/components/employee-detail/PasserEnCdiDialog';
import { ProlongerCddDialog } from '@/components/employee-detail/ProlongerCddDialog';
import { libelleContratEnCours } from '@/components/employee-detail/libelleContrat';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { toast } from '@/components/ui/use-toast';
import {
  debutDuCdi,
  debutDuContrat,
  etatDuContrat,
  jjmmaaaa,
  libelleFinDans,
  lignesDeLHistorique,
} from '@/features/employee-detail/contratEnCours';
import type { Employee } from '@/features/employee-detail/types';
import { peutCreerUnNouveauContrat } from '@/features/employee-detail/nouveauContrat';
import { aujourdhuiLocal } from '@/features/employee-exits/utils/dateDeDemande';
import { CONTRACT_TYPES } from '@/constants/contracts';
import { useActiveCompanyId } from '@/hooks/queries/useCompanyId';
import { queryKeys } from '@/lib/queryKeys';
import { cn } from '@/lib/utils';

/** Même liste de référence que la fiche du salarié. */
export const TYPES_CONTRAT = CONTRACT_TYPES;

function jour(iso: string | null | undefined): string {
  if (!iso) return '';
  return iso.slice(0, 10);
}

export function periodesPasseesVisibles(
  periodes: ContractPeriod[],
  hireDate: string | null | undefined,
  endDate: string | null | undefined,
): ContractPeriod[] {
  const debutFiche = jour(hireDate);
  const finFiche = jour(endDate);
  return periodes.filter((periode) => {
    if (!debutFiche) return true;
    return !(jour(periode.date_debut) === debutFiche && jour(periode.date_fin) === finFiche);
  });
}

export function EmployeeContractPeriodsCard({
  employee,
  onEmployeeUpdated,
  onCorriger,
}: {
  employee: Employee;
  onEmployeeUpdated?: (employee: Employee) => void;
  /** Ouvre la fiche pour corriger le contrat (erreur de saisie). */
  onCorriger?: () => void;
}) {
  const queryClient = useQueryClient();
  const companyId = useActiveCompanyId();
  const [nouveauContratOuvert, setNouveauContratOuvert] = useState(false);
  const [prolongerOuvert, setProlongerOuvert] = useState(false);
  const [cdiOuvert, setCdiOuvert] = useState(false);
  const [sortieOuverte, setSortieOuverte] = useState(false);
  const [ajoutOuvert, setAjoutOuvert] = useState(false);
  // Pas de type posé d'office : « CDD » pré-choisi sous le contrat en cours se lisait
  // « vous êtes en CDD » pour un salarié en CDI (retour du 04/12/2026).
  const [contractType, setContractType] = useState<string>('');
  const [dateDebut, setDateDebut] = useState('');
  const [dateFin, setDateFin] = useState('');

  const query = useQuery({
    queryKey: ['contract-periods', employee.id],
    queryFn: () => listContractPeriods(employee.id),
  });

  const ajouter = useMutation({
    mutationFn: () =>
      addContractPeriod(employee.id, {
        contract_type: contractType,
        date_debut: dateDebut,
        date_fin: dateFin,
      }),
    onSuccess: () => {
      setDateDebut('');
      setDateFin('');
      setContractType('');
      setAjoutOuvert(false);
      queryClient.invalidateQueries({ queryKey: ['contract-periods', employee.id] });
    },
    onError: () => {
      toast({ title: 'Le contrat n’a pas été enregistré.', variant: 'destructive' });
    },
  });

  const retirer = useMutation({
    mutationFn: (periodId: string) => deleteContractPeriod(employee.id, periodId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['contract-periods', employee.id] });
    },
  });

  const passees = periodesPasseesVisibles(
    query.data ?? [],
    employee.hire_date,
    employee.contract_end_date,
  );
  const anciennete = employee.seniority_reference_date || employee.hire_date;
  const etat = etatDuContrat(employee, aujourdhuiLocal());
  const historique = lignesDeLHistorique(employee);

  function relire() {
    queryClient.invalidateQueries({ queryKey: ['contract-periods', employee.id] });
    queryClient.invalidateQueries({ queryKey: queryKeys.employees(companyId) });
    queryClient.invalidateQueries({ queryKey: queryKeys.employee(companyId, employee.id) });
  }

  function direLesAvertissements(avertissements: string[]) {
    if (avertissements.length > 0) {
      toast({ title: 'À vérifier', description: avertissements.join(' '), variant: 'destructive' });
    }
  }

  // Succès confirmé et nommé, puis tout est relu : la fiche, la carte, la liste de paie.
  function nouveauContratEnregistre(resultat: NewContractResult<Employee>) {
    if (resultat.employee) onEmployeeUpdated?.(resultat.employee);
    relire();
    toast({ title: 'Nouveau contrat enregistré', description: resultat.message });
    direLesAvertissements(resultat.avertissements);
  }

  function gesteEnregistre(titre: string) {
    return (resultat: GesteContratResult<Employee>) => {
      if (resultat.employee) onEmployeeUpdated?.(resultat.employee);
      relire();
      toast({ title: titre, description: resultat.message });
      direLesAvertissements(resultat.avertissements);
    };
  }

  function soumettre(event: FormEvent) {
    event.preventDefault();
    if (!contractType) {
      toast({ title: 'Choisissez le type du contrat passé.', variant: 'destructive' });
      return;
    }
    if (!dateDebut || !dateFin || dateFin < dateDebut) {
      toast({
        title: 'Indiquez un début et une fin, la fin après le début.',
        variant: 'destructive',
      });
      return;
    }
    ajouter.mutate();
  }

  const type = employee.contract_type || 'type non renseigné';
  const titre =
    etat.genre === 'cdi'
      ? `CDI · depuis le ${jjmmaaaa(debutDuCdi(employee)) || 'début non renseigné'}`
      : `${type} · ${jjmmaaaa(debutDuContrat(employee)) || 'début non renseigné'} → ${
          jjmmaaaa(employee.contract_end_date) || 'en cours'
        }`;
  const finTexte = jjmmaaaa(etat.fin);
  const finCourte = finTexte.slice(0, 5);

  return (
    <Card>
      <CardHeader>
        <div className="flex items-start justify-between gap-3">
          <CardTitle>Contrats</CardTitle>
          {peutCreerUnNouveauContrat(employee.employment_status) ? (
            <Button type="button" size="sm" onClick={() => setNouveauContratOuvert(true)}>
              Nouveau contrat
            </Button>
          ) : null}
        </div>
        <CardDescription>
          {anciennete ? `Ancienneté depuis le ${jjmmaaaa(anciennete)}.` : 'Date d’ancienneté non renseignée.'}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div
          className={cn(
            'rounded-lg border px-4 py-3 text-sm',
            etat.alerte === 'depassee' && 'border-red-200',
          )}
          data-testid="contrat-en-cours"
        >
          <div className="flex items-center justify-between gap-3">
            <span className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
              {libelleContratEnCours(employee.contract_end_date)}
            </span>
            {etat.genre === 'cdd' && etat.alerte !== 'aucune' && etat.jours !== null ? (
              <span
                className={cn(
                  'rounded-full px-2.5 py-0.5 text-xs font-semibold',
                  etat.alerte === 'depassee' ? 'bg-red-100 text-red-800' : 'bg-amber-100 text-amber-800',
                )}
                data-testid="pastille-fin"
              >
                {libelleFinDans(etat.jours)}
              </span>
            ) : null}
          </div>
          <div className="mt-1 flex items-baseline justify-between gap-3">
            <span className="text-base font-semibold">{titre}</span>
            {onCorriger ? (
              <Button type="button" variant="link" size="sm" className="h-auto p-0" onClick={onCorriger}>
                Corriger
              </Button>
            ) : null}
          </div>

          {etat.genre === 'cdd' && etat.alerte === 'depassee' ? (
            <div role="alert" className="mt-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-red-900">
              <p className="font-medium">
                Le CDD a pris fin le {finTexte} et le salarié est toujours actif.
              </p>
              <p>
                Sans avenant signé avant cette date, la loi le considère en CDI (art. L1243-11).
                Martine ne calcule pas ses bulletins après le {finTexte} tant que ce n’est pas réglé.
              </p>
            </div>
          ) : null}

          {historique.length > 0 ? (
            <ul className="mt-3 space-y-1" data-testid="historique-contrat">
              {historique.map((ligne) => (
                <li key={`${ligne.date}-${ligne.texte}`} className="flex gap-3">
                  <span className="w-20 shrink-0 tabular-nums text-muted-foreground">
                    {jjmmaaaa(ligne.date) || '—'}
                  </span>
                  <span>{ligne.texte}</span>
                </li>
              ))}
            </ul>
          ) : null}

          {etat.genre === 'en_sortie' ? (
            <p className="mt-2 text-muted-foreground">Un départ est en cours : il se suit dans Départs.</p>
          ) : null}

          {etat.genre === 'cdd' ? (
            <>
              {etat.alerte === 'proche' ? (
                <p className="mt-3 font-medium">Que se passe-t-il le {finTexte} ?</p>
              ) : null}
              <div className="mt-3 flex flex-wrap gap-2">
                {etat.fin ? (
                  <Button
                    type="button"
                    size="sm"
                    variant={etat.alerte === 'proche' ? 'default' : 'outline'}
                    onClick={() => setProlongerOuvert(true)}
                  >
                    {etat.alerte === 'depassee'
                      ? `Prolonger (avenant signé avant le ${finCourte})`
                      : 'Prolonger le CDD'}
                  </Button>
                ) : null}
                <Button
                  type="button"
                  size="sm"
                  variant={etat.alerte === 'depassee' ? 'default' : 'outline'}
                  onClick={() => setCdiOuvert(true)}
                >
                  Passer en CDI
                </Button>
                <Button type="button" size="sm" variant="outline" onClick={() => setSortieOuverte(true)}>
                  Préparer la sortie
                </Button>
              </div>
            </>
          ) : null}
        </div>

        <div className="space-y-2 border-t pt-3">
          {query.isError ? (
            <p className="text-sm text-muted-foreground">Les contrats passés ne sont pas disponibles.</p>
          ) : passees.length > 0 ? (
            <>
              <p className="text-sm font-medium">Contrats passés</p>
              <ul className="space-y-2 text-sm">
                {passees.map((periode) => (
                  <li
                    key={periode.id}
                    className="flex items-center justify-between gap-3 rounded-md border px-3 py-2"
                  >
                    <span>
                      <span className="font-medium">{periode.contract_type}</span>
                      {' — '}
                      {jjmmaaaa(periode.date_debut)}
                      {' → '}
                      {jjmmaaaa(periode.date_fin)}
                    </span>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={() => retirer.mutate(periode.id)}
                    >
                      Retirer
                    </Button>
                  </li>
                ))}
              </ul>
            </>
          ) : null}
          <div className="flex items-center justify-between gap-3">
            {passees.length === 0 && !query.isError ? (
              <span className="text-sm text-muted-foreground">Contrats passés : aucun</span>
            ) : (
              <span />
            )}
            <Button
              type="button"
              variant="link"
              size="sm"
              className="h-auto p-0"
              aria-expanded={ajoutOuvert}
              onClick={() => setAjoutOuvert((v) => !v)}
            >
              {ajoutOuvert ? 'Fermer' : '+ Ajouter un contrat passé'}
            </Button>
          </div>
          {ajoutOuvert ? (
            <div className="space-y-3 rounded-md border bg-muted/30 p-3">
              <p className="text-xs text-muted-foreground">
                Pour garder la trace d’un contrat antérieur, déjà terminé (par exemple un CDD avant
                l’embauche actuelle). Le contrat en cours et la date d’ancienneté ne changent pas.
              </p>
              <form
                onSubmit={soumettre}
                className="grid gap-3 sm:grid-cols-4"
                data-testid="ajout-contrat-passe"
              >
                <div className="space-y-1">
                  <Label>Type du contrat passé</Label>
                  <Select value={contractType} onValueChange={setContractType}>
                    <SelectTrigger>
                      <SelectValue placeholder="Choisir" />
                    </SelectTrigger>
                    <SelectContent>
                      {TYPES_CONTRAT.map((t) => (
                        <SelectItem key={t} value={t}>
                          {t}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
                <div className="space-y-1">
                  <Label htmlFor="contrat-debut">Début</Label>
                  <Input id="contrat-debut" type="date" value={dateDebut} onChange={(e) => setDateDebut(e.target.value)} />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="contrat-fin">Fin</Label>
                  <Input id="contrat-fin" type="date" value={dateFin} onChange={(e) => setDateFin(e.target.value)} />
                </div>
                <div className="flex items-end">
                  <Button type="submit" variant="outline" disabled={ajouter.isPending}>
                    Ajouter ce contrat passé
                  </Button>
                </div>
              </form>
            </div>
          ) : null}
        </div>

        <ProlongerCddDialog
          open={prolongerOuvert}
          onOpenChange={setProlongerOuvert}
          employee={employee}
          onEnregistre={gesteEnregistre('CDD prolongé')}
          onPasserEnCdi={() => setCdiOuvert(true)}
        />
        <PasserEnCdiDialog
          open={cdiOuvert}
          onOpenChange={setCdiOuvert}
          employee={employee}
          onEnregistre={gesteEnregistre('Passage en CDI enregistré')}
        />
        {sortieOuverte ? (
          <CreateExitDialog
            open={sortieOuverte}
            onOpenChange={setSortieOuverte}
            onSuccess={relire}
            initialEmployeeId={employee.id}
            initialExitType="fin_cdd"
            initialLastWorkingDay={etat.fin ?? undefined}
          />
        ) : null}
        <NouveauContratDialog
          open={nouveauContratOuvert}
          onOpenChange={setNouveauContratOuvert}
          employeeId={employee.id}
          onEnregistre={nouveauContratEnregistre}
        />
      </CardContent>
    </Card>
  );
}
