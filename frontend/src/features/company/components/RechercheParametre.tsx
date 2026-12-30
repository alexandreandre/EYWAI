import { useEffect, useMemo, useRef, useState } from "react";

import {
  Command,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import {
  useAllerAuReglage,
  type CibleDeReglage,
} from "@/features/company/hooks/useAllerAuReglage";
import {
  chercherReglages,
  trouverReglage,
  type ContexteDeRecherche,
  type EntreeDeLIndex,
} from "@/features/company/lib/indexDesReglages";
import { useToast } from "@/hooks/use-toast";

const EXEMPLES = ["taux AT", "congés payés", "panier", "mutuelle", "maintien de salaire", "subrogation"];
const RESULTATS_MAX = 12;

type Props = ContexteDeRecherche & {
  /** Case demandée par un lien (« …&reglage= ») : on y va comme si elle venait d'être choisie. */
  demande?: string | null;
  onChoisir: (cible: CibleDeReglage) => void;
};

/** Le champ « Rechercher un paramètre » de la page société, visible sur tous les onglets. */
export default function RechercheParametre({
  demande = null,
  onChoisir,
  utilisateursVisibles,
  cseVisible,
}: Props): JSX.Element {
  const [requete, setRequete] = useState("");
  const [ouvert, setOuvert] = useState(false);
  const [cible, setCible] = useState<CibleDeReglage | null>(null);
  const { toast } = useToast();
  useAllerAuReglage(cible, () =>
    toast({
      title: "Cette carte ne s'affiche pas",
      description:
        "Elle n'a pas pu se charger, ou votre accès est en lecture seule. Rechargez la page et réessayez.",
      variant: "destructive",
    }),
  );

  const choisir = (entree: EntreeDeLIndex) => {
    const choix = { carte: entree.carte, libelle: entree.libelle, groupe: entree.groupe };
    setCible(choix);
    onChoisir(choix);
  };
  const choisirRef = useRef(choisir);
  choisirRef.current = choisir;
  useEffect(() => {
    const entree = demande ? trouverReglage(demande) : null;
    if (entree) choisirRef.current(entree);
  }, [demande]);

  const resultats = useMemo(
    () => chercherReglages(requete, { utilisateursVisibles, cseVisible }),
    [requete, utilisateursVisibles, cseVisible],
  );
  const montres = resultats.slice(0, RESULTATS_MAX);
  const saisie = requete.trim() !== "";

  return (
    <Command
      shouldFilter={false}
      loop
      label="Rechercher un paramètre"
      className="relative h-auto overflow-visible rounded-lg border bg-card [&_[cmdk-input-wrapper]]:border-0"
      onFocus={() => setOuvert(true)}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) setOuvert(false);
      }}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          if (saisie) setRequete("");
          else setOuvert(false);
        } else if (e.key !== "Tab") {
          setOuvert(true);
        }
      }}
    >
      <CommandInput
        value={requete}
        onValueChange={setRequete}
        placeholder="Rechercher un paramètre : taux AT, congés, panier, mutuelle…"
        aria-label="Rechercher un paramètre"
      />
      {ouvert ? (
        <CommandList
          // La liste garde le focus dans le champ : un clic dans la liste ne la ferme pas.
          onMouseDown={(e) => e.preventDefault()}
          className="absolute inset-x-0 top-full z-50 mt-1 max-h-[min(28rem,60vh)] rounded-lg border bg-popover shadow-lg"
        >
          {!saisie ? (
            <CommandGroup heading="Par exemple">
              {EXEMPLES.map((exemple) => (
                <CommandItem key={exemple} value={exemple} onSelect={() => setRequete(exemple)}>
                  {exemple}
                </CommandItem>
              ))}
            </CommandGroup>
          ) : montres.length === 0 ? (
            <div role="status" className="space-y-1 p-4 text-sm">
              <p className="font-medium">Aucun paramètre trouvé pour « {requete.trim()} ».</p>
              <p className="text-muted-foreground">
                Essayez un seul mot, par exemple « congés » ou « prévoyance ». Le salaire, le
                contrat ou la mutuelle d&apos;un seul salarié se règlent sur sa fiche, dans
                Collaborateurs.
              </p>
            </div>
          ) : (
            <CommandGroup
              heading={
                resultats.length > RESULTATS_MAX
                  ? `Les ${RESULTATS_MAX} premiers sur ${resultats.length} : ajoutez un mot pour préciser`
                  : `${resultats.length} paramètre${resultats.length > 1 ? "s" : ""}`
              }
            >
              {montres.map((r, i) => (
                <CommandItem
                  key={`${r.carte.id}-${r.groupe ?? ""}-${r.libelle}`}
                  value={`${i} ${r.carte.id} ${r.libelle}`}
                  disabled={r.indisponible !== null}
                  onSelect={() => {
                    setOuvert(false);
                    setRequete("");
                    choisir(r);
                  }}
                  className="flex-col items-start gap-0.5 py-2"
                >
                  <span className="font-medium">{r.libelle}</span>
                  <span className="text-xs text-muted-foreground">{r.chemin.join(" › ")}</span>
                  <span className="text-xs">
                    {r.fait} {r.effet}
                  </span>
                  {r.indisponible ? (
                    <span className="text-xs font-medium">{r.indisponible}</span>
                  ) : null}
                </CommandItem>
              ))}
            </CommandGroup>
          )}
        </CommandList>
      ) : null}
    </Command>
  );
}
