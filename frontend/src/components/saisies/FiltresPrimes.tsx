import { Check, ChevronsUpDown, Search } from 'lucide-react';
import { useState } from 'react';

import { Button } from '@/components/ui/button';
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from '@/components/ui/command';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { cn } from '@/lib/utils';

import type { SalarieDuMois, TypeDuMois } from './filtrageDesPrimes';

const TOUS = '__tous__';

/**
 * Chercher un salarié (liste filtrable au clavier) et choisir un type de prime
 * (04/12/2026). Le salarié choisi passe dans l'adresse (?employee=), comme le lien
 * « Corriger la variable » d'un bulletin.
 */
export function FiltresPrimes({
  salaries,
  types,
  salarieId,
  type,
  onSalarie,
  onType,
}: {
  salaries: SalarieDuMois[];
  types: TypeDuMois[];
  salarieId: string | null;
  type: string | null;
  onSalarie: (id: string | null) => void;
  onType: (type: string | null) => void;
}) {
  const [ouvert, setOuvert] = useState(false);
  const [recherche, setRecherche] = useState('');
  const choisi = salaries.find((s) => s.id === salarieId);
  // Rouverte, la liste repart d'une recherche vide : tous les salariés et
  // « Tous les salariés ». Elle gardait le nom cherché, et « Tous les
  // salariés » n'apparaissait plus (e2e du 04/12).
  const ouvrirOuFermer = (suivant: boolean) => {
    if (suivant) setRecherche('');
    setOuvert(suivant);
  };
  return (
    <div className="flex flex-col gap-2 sm:flex-row sm:items-center" data-testid="filtres-primes">
      <Popover open={ouvert} onOpenChange={ouvrirOuFermer}>
        <PopoverTrigger asChild>
          <Button
            variant="outline"
            role="combobox"
            aria-expanded={ouvert}
            className="w-full justify-between sm:w-[280px]"
            data-testid="filtre-primes-salarie"
          >
            <span className="flex items-center gap-2 truncate">
              <Search className="h-4 w-4 shrink-0 opacity-60" />
              {choisi ? choisi.nom : salarieId ? 'Salarié filtré' : 'Tous les salariés'}
            </span>
            <ChevronsUpDown className="ml-2 h-4 w-4 shrink-0 opacity-50" />
          </Button>
        </PopoverTrigger>
        <PopoverContent className="w-[--radix-popover-trigger-width] min-w-[280px] p-0">
          <Command>
            <CommandInput placeholder="Rechercher un salarié…" value={recherche} onValueChange={setRecherche} />
            <CommandList>
              <CommandEmpty>Aucun salarié avec une saisie ce mois-ci.</CommandEmpty>
              <CommandGroup>
                <CommandItem
                  value={TOUS}
                  onSelect={() => {
                    onSalarie(null);
                    setOuvert(false);
                  }}
                >
                  <Check className={cn('mr-2 h-4 w-4', salarieId ? 'opacity-0' : 'opacity-100')} />
                  Tous les salariés
                </CommandItem>
                {salaries.map((s) => (
                  <CommandItem
                    key={s.id}
                    value={`${s.recherche} ${s.id}`}
                    onSelect={() => {
                      onSalarie(s.id);
                      setOuvert(false);
                    }}
                  >
                    <Check className={cn('mr-2 h-4 w-4', s.id === salarieId ? 'opacity-100' : 'opacity-0')} />
                    <span className="flex-1 truncate">{s.nom}</span>
                    <span className="ml-2 text-xs text-muted-foreground">{s.nombre}</span>
                  </CommandItem>
                ))}
              </CommandGroup>
            </CommandList>
          </Command>
        </PopoverContent>
      </Popover>
      <Select value={type ?? TOUS} onValueChange={(v) => onType(v === TOUS ? null : v)}>
        <SelectTrigger className="w-full sm:w-[280px]" data-testid="filtre-primes-type">
          <SelectValue placeholder="Toutes les primes" />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={TOUS}>Toutes les primes</SelectItem>
          {types.map((t) => (
            <SelectItem key={t.type} value={t.type}>
              {t.type} ({t.nombre})
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}
