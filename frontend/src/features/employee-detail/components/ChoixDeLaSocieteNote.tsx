import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Plus, StickyNote, X } from 'lucide-react';

import { updateEmployee } from '@/api/employees';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import type { Employee } from '@/features/employee-detail/types';
import {
  ajouterUnChoix,
  choixDeLaSociete,
  origineDuChoix,
  retirerUnChoix,
  type ChoixDeLaSociete,
} from '@/features/employee-detail/utils/choixDeLaSociete';
import { useToast } from '@/hooks/use-toast';

type Props = {
  employeeId: string;
  employee: Employee;
  /** RH qui peut modifier la fiche : ajouter ou retirer une note. */
  canEdit: boolean;
  /** Qui ajoute la note : gardé en base, pas affiché. */
  auteur: string;
  onEmployeeUpdated: (employee: Employee) => void;
};

/**
 * Note jaune permanente des choix de la société (lot BP, 26/12/2026) : Martine applique
 * le choix, la fiche dit lequel et quel écrit manque, le bulletin n'en dit rien.
 * Mots neutres et date seule à l'écran (retour d'Elsa du 28/12/2026).
 * Sans note : rien pour un lecteur, une ligne discrète pour la RH.
 */
export function ChoixDeLaSocieteNote({ employeeId, employee, canEdit, auteur, onEmployeeUpdated }: Props) {
  const { toast } = useToast();
  const notes = choixDeLaSociete(employee.specificites_paie);
  const [ouvert, setOuvert] = useState(false);
  const [texte, setTexte] = useState('');

  const enregistrer = useMutation({
    mutationFn: (liste: ChoixDeLaSociete[]) =>
      updateEmployee(employeeId, { specificites_paie: { choix_societe: liste } }),
    onSuccess: (maj) => {
      onEmployeeUpdated(maj);
      setTexte('');
      setOuvert(false);
    },
    onError: () =>
      toast({ title: 'Erreur', description: "La note n'a pas été enregistrée.", variant: 'destructive' }),
  });

  if (notes.length === 0 && !canEdit) return null;

  if (notes.length === 0 && !ouvert) {
    return (
      <div>
        <Button type="button" variant="ghost" size="sm" className="h-7 px-2 text-xs text-muted-foreground" onClick={() => setOuvert(true)}>
          <Plus className="mr-1 h-3 w-3" />
          Noter un choix de la société
        </Button>
      </div>
    );
  }

  return (
    <div className="rounded-lg border border-yellow-300 bg-yellow-50 p-3 text-sm text-yellow-950">
      <div className="flex items-center gap-2 font-medium">
        <StickyNote className="h-4 w-4 text-yellow-700" />
        Choix de la société
      </div>
      <p className="mt-0.5 text-xs text-yellow-900/80">
        Martine applique ce choix. L&apos;accord ou l&apos;avenant écrit reste à verser au dossier.
      </p>
      {notes.length > 0 ? (
        <ul className="mt-2 space-y-1.5">
          {notes.map((note, i) => (
            <li key={`${note.le ?? ''}-${i}`} className="flex items-start gap-2">
              <span className="flex-1">
                {note.texte}
                {origineDuChoix(note) ? (
                  <span className="ml-1 text-xs text-yellow-900/70">({origineDuChoix(note)})</span>
                ) : null}
              </span>
              {canEdit ? (
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  className="h-6 w-6 text-yellow-900/70"
                  aria-label="Retirer la note"
                  disabled={enregistrer.isPending}
                  onClick={() => enregistrer.mutate(retirerUnChoix(notes, i))}
                >
                  <X className="h-3.5 w-3.5" />
                </Button>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}
      {canEdit && ouvert ? (
        <div className="mt-2 space-y-2">
          <Textarea
            value={texte}
            onChange={(e) => setTexte(e.target.value)}
            placeholder="Ex. : passage à 28 h au 01/10/2026 sans avenant signé"
            className="bg-white text-sm"
            rows={2}
          />
          <div className="flex gap-2">
            <Button
              type="button"
              size="sm"
              disabled={!texte.trim() || enregistrer.isPending}
              onClick={() => enregistrer.mutate(ajouterUnChoix(notes, texte, auteur))}
            >
              Enregistrer
            </Button>
            <Button type="button" size="sm" variant="ghost" onClick={() => setOuvert(false)}>
              Annuler
            </Button>
          </div>
        </div>
      ) : null}
      {canEdit && !ouvert && notes.length > 0 ? (
        <Button type="button" variant="ghost" size="sm" className="mt-1 h-7 px-2 text-xs text-yellow-900/80" onClick={() => setOuvert(true)}>
          <Plus className="mr-1 h-3 w-3" />
          Ajouter
        </Button>
      ) : null}
    </div>
  );
}
