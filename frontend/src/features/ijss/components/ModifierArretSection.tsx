/**
 * « Modifier l'arrêt » dans le détail d'un arrêt (Arrêts & IJ) : nature, type
 * d'arrêt et subrogation, sans l'annuler (retour d'Elsa du 09/12/2026 : annuler
 * puis ressaisir pour retirer la subrogation avait changé un accident du travail
 * en arrêt maladie). Les jours, pièces et IJ saisies restent.
 */
import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Loader2 } from 'lucide-react';
import * as absencesApi from '@/api/absences';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { useToast } from '@/hooks/use-toast';
import { getUserErrorMessage } from '@/lib/errorMessages';
import { invaliderApresAbsence } from '@/lib/invalidationsAbsences';
import {
  changementsArret,
  choixInitial,
  naturesProposees,
  subrogationAChoisir,
  typeApresNature,
  typesProposes,
  type ArretModifiable,
  type ChoixArret,
} from '@/lib/modificationArret';

export function ModifierArretSection({
  absenceId,
  arret,
  onModifie,
}: {
  absenceId: string;
  arret: ArretModifiable;
  onModifie: () => void;
}) {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [ouvert, setOuvert] = useState(false);
  const [choix, setChoix] = useState<ChoixArret>(() => choixInitial(arret));
  const typeInitial = arret.arret_type;
  const changements = changementsArret(arret, choix);

  const mut = useMutation({
    mutationFn: () => absencesApi.modifierArret(absenceId, changements ?? {}),
    onSuccess: (reponse) => {
      const notes = reponse?.data?.notes ?? [];
      toast({ title: 'Arrêt modifié', description: notes.join(' ') || undefined });
      void invaliderApresAbsence(queryClient);
      setOuvert(false);
      onModifie();
    },
    onError: (e: unknown) =>
      toast({ variant: 'destructive', title: "L'arrêt n'a pas été modifié", description: getUserErrorMessage(e) }),
  });

  if (!ouvert) {
    return (
      <Button
        variant="outline"
        size="sm"
        data-testid="modifier-arret"
        onClick={() => {
          setChoix(choixInitial(arret));
          setOuvert(true);
        }}
      >
        Modifier la nature ou la subrogation
      </Button>
    );
  }

  return (
    <div className="space-y-3 rounded-md border p-4" data-testid="modifier-arret-form">
      <div className="grid gap-1">
        <Label htmlFor="modifier-arret-nature">Nature de l&apos;arrêt</Label>
        <Select
          value={choix.nature}
          onValueChange={(nature) =>
            setChoix((c) => ({ ...c, nature, arretType: typeApresNature(nature, c.arretType, typeInitial) }))
          }
        >
          <SelectTrigger id="modifier-arret-nature"><SelectValue /></SelectTrigger>
          <SelectContent>
            {naturesProposees(typeInitial).map((n) => (
              <SelectItem key={n.value} value={n.value}>{n.label}</SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <div className="grid gap-1">
        <Label htmlFor="modifier-arret-type">Type d&apos;arrêt</Label>
        <Select value={choix.arretType} onValueChange={(arretType) => setChoix((c) => ({ ...c, arretType }))}>
          <SelectTrigger id="modifier-arret-type"><SelectValue /></SelectTrigger>
          <SelectContent>
            {typesProposes(choix.nature, typeInitial).map((t) => (
              <SelectItem key={t.value} value={t.value}>{t.label}</SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      {subrogationAChoisir(choix.arretType) && (
        <div className="grid gap-1">
          <Label htmlFor="modifier-arret-subrogation">Subrogation</Label>
          <Select
            value={choix.subrogation ? 'oui' : 'non'}
            onValueChange={(v) => setChoix((c) => ({ ...c, subrogation: v === 'oui' }))}
          >
            <SelectTrigger id="modifier-arret-subrogation"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="oui">Oui : la CPAM verse les IJ à la société</SelectItem>
              <SelectItem value="non">Non : la CPAM verse les IJ au salarié</SelectItem>
            </SelectContent>
          </Select>
          {arret.subrogation_saisie === false && (
            <p className="text-xs text-muted-foreground">
              Rien n&apos;était saisi sur cet arrêt : c&apos;est la règle de la société. Ce choix sera enregistré.
            </p>
          )}
        </div>
      )}
      <p className="text-xs text-muted-foreground">
        Les jours de l&apos;arrêt ne changent pas. Pour changer ses dates, annulez-le puis ressaisissez-le.
      </p>
      <div className="flex gap-2">
        <Button
          size="sm"
          data-testid="modifier-arret-enregistrer"
          disabled={!changements || mut.isPending}
          onClick={() => mut.mutate()}
        >
          {mut.isPending && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
          Enregistrer
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setOuvert(false)} disabled={mut.isPending}>
          Retour
        </Button>
      </div>
    </div>
  );
}
