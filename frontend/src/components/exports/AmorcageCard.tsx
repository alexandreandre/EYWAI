// Carte « Signalements d'amorçage » de l'onglet DSN (carte Notion d'Elsa).
// Embauche (motif 01) ou changement de logiciel (motif 07) : un signalement par
// salarié, qui rend son dernier taux PAS sous 5 jours. Rien n'est déposé d'ici :
// le fichier se télécharge.

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Download, KeyRound } from "lucide-react";
import {
  fichierAmorcage,
  genererAmorcage,
  type AmorcageGenere,
  type MotifAmorcage,
  type RemarqueAmorcage,
} from "@/api/exports";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { useToast } from "@/hooks/use-toast";
import { downloadBlob } from "@/lib/downloadBlob";
import { moisParDefaut } from "@/features/net-entreprises/utils/essaiApi";
import { moisEnCours } from "./amorcage";

const CAS: Record<MotifAmorcage, { titre: string; aide: string; mois: string }> = {
  "01": {
    titre: "Nouveaux embauchés",
    aide:
      "Le jour de l'entrée du salarié, avant sa première DSN. Le signalement part aussi à la mutuelle et à la " +
      "prévoyance. Il ne remplace pas la DPAE.",
    mois: "Entrés en",
  },
  "07": {
    titre: "Tous les salariés (changement de logiciel)",
    aide: "Le jour où Martine dépose les DSN à la place du logiciel d'avant.",
    mois: "Salariés de la DSN de",
  },
};

function Remarques({ titre, lignes }: { titre: string; lignes: RemarqueAmorcage[] }) {
  if (lignes.length === 0) return null;
  return (
    <div>
      <p className="font-medium">{titre}</p>
      <ul className="list-disc pl-5">
        {lignes.map((l, i) => (
          <li key={`${l.nom}-${l.prenom}-${i}`}>
            {l.prenom} {l.nom} : {l.raison}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function AmorcageCard() {
  const { toast } = useToast();
  const [motif, setMotif] = useState<MotifAmorcage>("01");
  const [periodes, setPeriodes] = useState<Record<MotifAmorcage, string>>({
    "01": moisEnCours(),
    "07": moisParDefaut(),
  });
  const [resultat, setResultat] = useState<AmorcageGenere | null>(null);
  const periode = periodes[motif];

  const generer = useMutation({
    mutationFn: () => genererAmorcage(periode, motif),
    onSuccess: (r) => {
      setResultat(r);
      if (r.salaries.length > 0) downloadBlob(fichierAmorcage(r), r.nom_fichier);
    },
    onError: (e: unknown) => {
      const err = e as { response?: { data?: { detail?: string } } };
      toast({
        title: "Signalements d'amorçage",
        description: err.response?.data?.detail ?? "Le fichier n'a pas pu être construit.",
        variant: "destructive",
      });
    },
  });

  // Un résultat affiché est toujours celui du cas et du mois choisis.
  const choisirMotif = (valeur: string) => {
    setMotif(valeur as MotifAmorcage);
    setResultat(null);
  };
  const choisirPeriode = (valeur: string) => {
    setPeriodes((avant) => ({ ...avant, [motif]: valeur }));
    setResultat(null);
  };

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center gap-2">
          <KeyRound className="h-5 w-5 text-primary" />
          <CardTitle className="text-lg">Signalements d&apos;amorçage</CardTitle>
        </div>
        <CardDescription>
          Un signalement par salarié, qui rend son dernier taux de prélèvement à la source sous 5 jours. Le compte
          rendu des taux (type 94) se dépose ensuite dans Taux PAS. Facultatif, mais conseillé.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <RadioGroup value={motif} onValueChange={choisirMotif} disabled={generer.isPending}>
          {(Object.keys(CAS) as MotifAmorcage[]).sort().map((m) => (
            <div key={m} className="flex items-start gap-2">
              <RadioGroupItem value={m} id={`amorcage-motif-${m}`} className="mt-0.5" />
              <Label htmlFor={`amorcage-motif-${m}`} className="space-y-1 font-normal">
                <span className="font-medium">{CAS[m].titre}</span>
                <span className="block text-muted-foreground">{CAS[m].aide}</span>
              </Label>
            </div>
          ))}
        </RadioGroup>
        <div className="flex flex-wrap items-end gap-3">
          <div className="space-y-1">
            <Label htmlFor="amorcage-periode">{CAS[motif].mois}</Label>
            <Input
              id="amorcage-periode"
              type="month"
              value={periode}
              disabled={generer.isPending}
              onChange={(e) => choisirPeriode(e.target.value)}
              className="w-44"
            />
          </div>
          <Button onClick={() => generer.mutate()} disabled={!periode || generer.isPending}>
            <Download className="mr-2 h-4 w-4" />
            {generer.isPending ? "Préparation…" : "Préparer le fichier"}
          </Button>
        </div>
        {resultat && (
          <div className="space-y-2 rounded-md border p-3 text-sm">
            <p>{resultat.message}</p>
            {resultat.salaries.length > 0 && (
              <p className="text-muted-foreground">
                {resultat.salaries
                  .slice(0, 8)
                  .map((s) => `${s.prenom} ${s.nom}`)
                  .join(", ")}
                {resultat.salaries.length > 8 ? ` et ${resultat.salaries.length - 8} autres` : ""}
              </p>
            )}
            <Remarques titre="Pas dans le fichier" lignes={resultat.exclus} />
            <Remarques titre="Dans le fichier, à vérifier" lignes={resultat.avis} />
            {resultat.salaries.length > 0 && (
              <Button
                variant="link"
                className="h-auto p-0"
                onClick={() => downloadBlob(fichierAmorcage(resultat), resultat.nom_fichier)}
              >
                Télécharger à nouveau ({resultat.nom_fichier})
              </Button>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export default AmorcageCard;
