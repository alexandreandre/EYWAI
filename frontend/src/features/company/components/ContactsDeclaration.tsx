import { Plus, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  casesDuContact,
  cocherDestinataire,
  estDestinataire,
  nouveauContact,
  sansDestinataire,
  type GroupeDeContact,
} from '@/features/company/utils/contactsDeclaration';

const CHAMPS: { cle: 'nom' | 'email' | 'telephone'; libelle: string }[] = [
  { cle: 'nom', libelle: 'Nom' },
  { cle: 'email', libelle: 'Adresse électronique' },
  { cle: 'telephone', libelle: 'Téléphone' },
];

/** Une ligne par personne, ses destinataires à cocher ; la DSN garde un contact par destinataire. */
export function ContactsDeclaration({
  groupes,
  onChange,
  disabled,
}: {
  groupes: GroupeDeContact[];
  onChange: (groupes: GroupeDeContact[]) => void;
  disabled: boolean;
}) {
  const remplacer = (index: number, groupe: GroupeDeContact) =>
    onChange(groupes.map((g, i) => (i === index ? groupe : g)));

  return (
    <section className="space-y-3">
      <h4 className="text-sm font-medium">Contacts de la déclaration</h4>
      <p className="text-xs text-muted-foreground">
        Une ligne par personne. Cochez pour quels organismes elle est le contact : la DSN porte un
        contact par case cochée.
      </p>
      {groupes.length === 0 && (
        <p className="text-sm text-muted-foreground">Aucun contact : ajoutez-en au moins un.</p>
      )}
      {groupes.map((groupe, index) => (
        <div key={index} className="space-y-3 rounded-md border p-3">
          <div className="grid items-end gap-2 sm:grid-cols-[1fr_1fr_1fr_auto]">
            {CHAMPS.map(({ cle, libelle }) => (
              <div key={cle} className="space-y-1">
                <Label htmlFor={`dsn-contact-${cle}-${index}`}>{libelle}</Label>
                <Input
                  id={`dsn-contact-${cle}-${index}`}
                  value={groupe[cle]}
                  disabled={disabled}
                  onChange={(e) => remplacer(index, { ...groupe, [cle]: e.target.value })}
                />
              </div>
            ))}
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label="Retirer ce contact"
              disabled={disabled}
              onClick={() => onChange(groupes.filter((_, i) => i !== index))}
            >
              <Trash2 className="h-4 w-4" />
            </Button>
          </div>
          <fieldset className="space-y-2">
            <legend className="text-sm font-medium">Destinataires</legend>
            <div className="grid gap-x-4 gap-y-1.5 sm:grid-cols-2">
              {casesDuContact(groupe).map(({ code, libelle }) => (
                <label key={code} className="flex items-start gap-2 text-sm">
                  <Checkbox
                    className="mt-0.5"
                    checked={estDestinataire(groupe, code)}
                    disabled={disabled}
                    onCheckedChange={(coche) => remplacer(index, cocherDestinataire(groupe, code, coche === true))}
                  />
                  <span>
                    <span className="tabular-nums text-muted-foreground">{code}</span> {libelle}
                  </span>
                </label>
              ))}
            </div>
            {sansDestinataire(groupe) && (
              <p className="text-sm text-destructive">
                Cochez au moins un destinataire, sinon ce contact ne peut pas être enregistré.
              </p>
            )}
          </fieldset>
        </div>
      ))}
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={disabled}
        onClick={() => onChange([...groupes, nouveauContact(groupes)])}
      >
        <Plus className="mr-1 h-4 w-4" /> Ajouter un contact
      </Button>
    </section>
  );
}
