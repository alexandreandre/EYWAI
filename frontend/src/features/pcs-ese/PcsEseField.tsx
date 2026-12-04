import { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Check, ChevronsUpDown } from 'lucide-react';
import { getPropositionPcsEse, getReferentielPcsEse } from '@/api/pcsEse';
import { Button } from '@/components/ui/button';
import {
  Command,
  CommandEmpty,
  CommandInput,
  CommandItem,
  CommandList,
} from '@/components/ui/command';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { cn } from '@/lib/utils';
import {
  MENTION_ECAP,
  alerteCodePcsCadre,
  estCadre,
  filtrerRubriques,
  libelleCode,
  prochainEtat,
  texteChangement,
  SUIVI_PCS_INITIAL,
  type ChangementPcs,
  type SuiviPcs,
} from '@/features/pcs-ese/pcsEse';

/** Lignes affichées à la fois : la recherche affine, la liste reste rapide. */
const LIGNES_AFFICHEES = 80;

type Props = {
  value: string;
  onChange: (code: string) => void;
  poste: string;
  statut: string;
  employeeId?: string;
  /** Contrat d'apprentissage : Martine propose le code du métier préparé (04/12/2026). */
  apprenti?: boolean;
  /** Niveau de diplôme préparé (S21.G00.30.025) ; s'il manque, l'écran le dit. */
  diplomePrepare?: string | null;
  changement?: ChangementPcs | null;
  disabled?: boolean;
  /** État gardé par le parent, pour survivre au démontage du champ (onglets). */
  suivi?: SuiviPcs;
  onSuivi?: (suivi: SuiviPcs) => void;
};

function useRetarde(valeur: string, delaiMs: number): string {
  const [retardee, setRetardee] = useState(valeur);
  useEffect(() => {
    const t = setTimeout(() => setRetardee(valeur), delaiMs);
    return () => clearTimeout(t);
  }, [valeur, delaiMs]);
  return retardee;
}

/**
 * Le code PCS-ESE choisi dans la liste officielle, avec la proposition de Martine :
 * pré-rempli quand elle est sûre (et la raison dite), sinon trois codes probables.
 */
export function PcsEseField({
  value,
  onChange,
  poste,
  statut,
  employeeId,
  apprenti = false,
  diplomePrepare,
  changement,
  disabled,
  suivi: suiviParent,
  onSuivi,
}: Props) {
  const [ouvert, setOuvert] = useState(false);
  const [recherche, setRecherche] = useState('');
  const { data: rubriques = [], isLoading } = useQuery({
    queryKey: ['pcs-ese-referentiel'],
    queryFn: getReferentielPcsEse,
    staleTime: Infinity,
  });
  const posteRetarde = useRetarde(poste.trim(), 400);
  const { data: proposition } = useQuery({
    queryKey: ['pcs-ese-proposition', posteRetarde, statut, employeeId ?? null, apprenti, diplomePrepare ?? ''],
    queryFn: () =>
      getPropositionPcsEse({
        poste: posteRetarde,
        statut,
        ...(employeeId ? { employee_id: employeeId } : {}),
        ...(apprenti ? { apprenti: true, diplome_prepare: diplomePrepare ?? '' } : {}),
      }),
    enabled: posteRetarde.length >= 2 && !!statut,
    staleTime: 60_000,
  });

  // Martine suit sa proposition tant que la RH n'a rien choisi ; un choix de la RH est définitif.
  const [suiviLocal, setSuiviLocal] = useState<SuiviPcs>(SUIVI_PCS_INITIAL);
  const suivi = suiviParent ?? suiviLocal;
  const setSuivi = onSuivi ?? setSuiviLocal;
  const { prerempli, rhAChoisi } = suivi;
  useEffect(() => {
    const suite = prochainEtat({ valeur: value, prerempli, rhAChoisi, proposition });
    if (!suite) return;
    if (suite.prerempli !== prerempli) setSuivi({ prerempli: suite.prerempli, rhAChoisi });
    if (suite.code !== value) onChange(suite.code);
  }, [proposition, value, prerempli, rhAChoisi, onChange, setSuivi]);
  const choisir = (code: string) => {
    setSuivi({ prerempli: null, rhAChoisi: true });
    onChange(code);
  };

  const proposes = useMemo(
    () => (proposition?.candidats ?? []).map((c) => ({ code: c.code, raison: c.raison })),
    [proposition],
  );
  const cadre = estCadre(statut);
  const lignes = useMemo(
    () =>
      filtrerRubriques(rubriques, recherche, { poste, proposes, groupeEnTete: cadre ? '3' : undefined }).slice(
        0,
        LIGNES_AFFICHEES,
      ),
    [rubriques, recherche, poste, proposes, cadre],
  );
  const horsListe = !!value && rubriques.length > 0 && !rubriques.some((r) => r.code === value);
  // Un code d'employé ou « 9999 » sur un cadre : signalé, et les codes probables proposés.
  const alerteCadre = alerteCodePcsCadre(value, statut);
  const codeVide = value.trim() === '' || value.trim() === '9999';
  const codeARevoir = codeVide || !!alerteCadre;
  const proposeParMartine = !!proposition?.sur && !!prerempli && prerempli.code === value;
  const changementTexte = texteChangement(changement, value);

  return (
    <div className="space-y-2">
      <Popover open={ouvert} onOpenChange={setOuvert}>
        <PopoverTrigger asChild>
          <Button
            type="button"
            variant="outline"
            role="combobox"
            aria-expanded={ouvert}
            aria-label="Code PCS-ESE"
            disabled={disabled || isLoading}
            className="w-full justify-between font-normal"
          >
            <span className="truncate text-left">
              {value ? libelleCode(rubriques, value) : 'Choisir un code PCS-ESE'}
            </span>
            <ChevronsUpDown className="h-4 w-4 shrink-0 opacity-50" />
          </Button>
        </PopoverTrigger>
        <PopoverContent className="w-[min(36rem,90vw)] p-0" align="start">
          <Command shouldFilter={false}>
            <CommandInput
              placeholder="Code, intitulé ou métier (ex. soudeur)…"
              value={recherche}
              onValueChange={setRecherche}
            />
            <CommandList>
              <CommandEmpty>Aucun code ne correspond.</CommandEmpty>
              {lignes.map(({ rubrique, metier, propose }) => (
                <CommandItem
                  key={rubrique.code}
                  value={rubrique.code}
                  onSelect={() => {
                    choisir(rubrique.code);
                    setOuvert(false);
                    setRecherche('');
                  }}
                >
                  <Check className={cn('mr-2 h-4 w-4 shrink-0', value === rubrique.code ? 'opacity-100' : 'opacity-0')} />
                  <span className="flex flex-col">
                    <span>
                      <span className="font-medium">{rubrique.code}</span> — {rubrique.libelle}
                    </span>
                    {propose ? <span className="text-xs opacity-75">Proposé par Martine : {propose}</span> : null}
                    {metier ? <span className="text-xs opacity-75">Métier : {metier}</span> : null}
                    {rubrique.ecap ? <span className="text-xs opacity-75">{MENTION_ECAP}</span> : null}
                  </span>
                </CommandItem>
              ))}
            </CommandList>
          </Command>
        </PopoverContent>
      </Popover>

      {horsListe ? (
        <p className="text-xs text-destructive">
          « {value} » n'est pas dans la liste officielle (table DSN PCSESE) : choisissez un code.
        </p>
      ) : null}

      {alerteCadre ? (
        <p className="text-xs text-amber-700 dark:text-amber-400" role="status">
          {alerteCadre}
        </p>
      ) : null}

      {proposeParMartine ? (
        <p className="text-xs text-muted-foreground">
          Proposé par Martine : {proposition?.raison}
          {proposition?.ecap ? ` ${MENTION_ECAP}` : ''} Vous pouvez le changer.
        </p>
      ) : null}

      {codeARevoir && proposition?.candidats.length ? (
        <div className="space-y-1">
          <p className="text-xs text-muted-foreground">
            {proposition.raison} {proposition.sur ? 'Code proposé :' : 'Codes probables :'}
          </p>
          <div className="flex flex-col gap-1">
            {proposition.candidats.map((c) => (
              <Button
                key={c.code}
                type="button"
                variant="outline"
                size="sm"
                className="h-auto justify-start whitespace-normal py-1 text-left font-normal"
                onClick={() => choisir(c.code)}
              >
                <span className="flex flex-col">
                  <span>
                    <span className="font-medium">{c.code}</span> — {c.libelle}
                  </span>
                  <span className="text-xs text-muted-foreground">
                    {c.raison}
                    {c.ecap && !c.raison.includes('ECAP') ? ` ${MENTION_ECAP}` : ''}
                  </span>
                </span>
              </Button>
            ))}
          </div>
        </div>
      ) : null}

      {!proposition?.sur && codeARevoir && proposition && !proposition.candidats.length ? (
        <div className="space-y-1">
          <p className="text-xs text-muted-foreground">{proposition.raison}</p>
          {cadre ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={disabled || isLoading}
              onClick={() => {
                setRecherche('');
                setOuvert(true);
              }}
            >
              Voir les codes des cadres (groupe 3)
            </Button>
          ) : null}
        </div>
      ) : null}

      {proposition?.a_completer ? (
        <p className="text-xs text-amber-700" data-testid="pcs-a-completer">
          {proposition.a_completer}
        </p>
      ) : null}

      {changementTexte ? <p className="text-xs text-muted-foreground">{changementTexte}</p> : null}
    </div>
  );
}
