import { useEffect, useState, type ComponentProps } from 'react';
import { Input } from '@/components/ui/input';
import { heuresDeLaCase, nettoyerSaisieHeures } from '@/lib/weekTemplateDays';

type ProprietesDuChamp = Omit<ComponentProps<typeof Input>, 'value' | 'onChange' | 'type'>;

/**
 * Case d'heures d'un modèle de semaine, en texte : « 7,5 » comme « 7.5 ».
 * Le champ « nombre » du navigateur rendait vide une virgule, et le jour
 * passait en non travaillé à l'application (séance du 04/12).
 */
export function ChampHeuresTexte({
  valeur,
  onValeur,
  ...props
}: ProprietesDuChamp & { valeur: string; onValeur: (texte: string) => void }) {
  return (
    <Input
      {...props}
      type="text"
      inputMode="decimal"
      autoComplete="off"
      value={valeur}
      onChange={(e) => onValeur(nettoyerSaisieHeures(e.target.value))}
    />
  );
}

/** La même case pour une valeur en nombre : le texte tapé reste tel quel pendant la saisie. */
export function ChampHeuresNombre({
  heures,
  onHeures,
  ...props
}: ProprietesDuChamp & { heures: number; onHeures: (heures: number) => void }) {
  const [texte, setTexte] = useState(() => String(heures).replace('.', ','));
  useEffect(() => {
    // Une valeur posée de l'extérieur (modèle de la bibliothèque) remplace le texte.
    setTexte((avant) => (heuresDeLaCase(avant) === heures ? avant : String(heures).replace('.', ',')));
  }, [heures]);
  return (
    <ChampHeuresTexte
      {...props}
      valeur={texte}
      onValeur={(suivant) => {
        setTexte(suivant);
        onHeures(heuresDeLaCase(suivant));
      }}
    />
  );
}
