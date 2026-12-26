// Carte « Signalements d'amorçage » de l'onglet DSN (lot 12, carte Notion d'Elsa).
// Changement de logiciel (motif 07) : un signalement par salarié, qui rend son
// dernier taux PAS sous 5 jours. Rien n'est déposé d'ici : le fichier se télécharge.

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Download, KeyRound } from "lucide-react";
import { fichierAmorcage, genererAmorcage, type AmorcageGenere } from "@/api/exports";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useToast } from "@/hooks/use-toast";
import { downloadBlob } from "@/lib/downloadBlob";
import { moisParDefaut } from "@/features/net-entreprises/utils/essaiApi";

export function AmorcageCard() {
  const { toast } = useToast();
  const [periode, setPeriode] = useState(moisParDefaut());
  const [resultat, setResultat] = useState<AmorcageGenere | null>(null);

  const generer = useMutation({
    mutationFn: () => genererAmorcage(periode),
    onSuccess: (r) => {
      setResultat(r);
      downloadBlob(fichierAmorcage(r), r.nom_fichier);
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

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center gap-2">
          <KeyRound className="h-5 w-5 text-primary" />
          <CardTitle className="text-lg">Signalements d&apos;amorçage (changement de logiciel)</CardTitle>
        </div>
        <CardDescription>
          Le jour où Martine dépose les DSN à la place du logiciel d&apos;avant : un signalement par salarié, qui rend
          son dernier taux de prélèvement à la source sous 5 jours et les références de son dernier contrat. Le compte
          rendu des taux (type 94) se dépose ensuite dans Taux PAS. Facultatif, mais conseillé.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex flex-wrap items-end gap-3">
          <div className="space-y-1">
            <Label htmlFor="amorcage-periode">Salariés de la DSN de</Label>
            <Input
              id="amorcage-periode"
              type="month"
              value={periode}
              onChange={(e) => setPeriode(e.target.value)}
              className="w-44"
            />
          </div>
          <Button onClick={() => generer.mutate()} disabled={!periode || generer.isPending}>
            <Download className="mr-2 h-4 w-4" />
            {generer.isPending ? "Préparation…" : "Préparer le fichier"}
          </Button>
        </div>
        {resultat && (
          <div className="space-y-1 rounded-md border p-3 text-sm">
            <p>{resultat.message}</p>
            <p className="text-muted-foreground">
              {resultat.salaries
                .slice(0, 8)
                .map((s) => `${s.prenom} ${s.nom}`)
                .join(", ")}
              {resultat.salaries.length > 8 ? ` et ${resultat.salaries.length - 8} autres` : ""}
            </p>
            <Button variant="link" className="h-auto p-0" onClick={() => downloadBlob(fichierAmorcage(resultat), resultat.nom_fichier)}>
              Télécharger à nouveau ({resultat.nom_fichier})
            </Button>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export default AmorcageCard;
