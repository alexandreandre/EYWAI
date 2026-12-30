import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Plus } from "lucide-react";

import { ajouterModelesFournis, getModelesFournis } from "@/api/interviewTemplates";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useToast } from "@/components/ui/use-toast";

/** Les modèles que Martine fournit et que la société n'a pas encore. Vide : rien ne s'affiche. */
export function ModelesFournisPanel({ companyId }: { companyId: string }) {
  const { toast } = useToast();
  const queryClient = useQueryClient();

  const {
    data: modeles = [],
    isError,
    refetch,
  } = useQuery({
    queryKey: ["interview-templates", companyId, "fournis"],
    queryFn: async () => (await getModelesFournis()).data,
    enabled: !!companyId,
  });

  const ajout = useMutation({
    mutationFn: async (cles: string[]) => (await ajouterModelesFournis(cles)).data,
    onSuccess: (ajoutes) => {
      toast({
        title: ajoutes.length > 1 ? `${ajoutes.length} modèles ajoutés` : "Modèle ajouté",
        description:
          ajoutes.length > 1
            ? "Vous pouvez les modifier dans la liste ci-dessous."
            : "Vous pouvez le modifier dans la liste ci-dessous.",
      });
    },
    onError: (err: Error) => {
      const detail = (err as { response?: { data?: { detail?: unknown } } }).response?.data?.detail;
      toast({
        title: "Modèle non ajouté",
        description: typeof detail === "string" ? detail : "Réessayez dans un instant.",
        variant: "destructive",
      });
    },
    // Même après un refus : une partie des modèles a pu être ajoutée.
    onSettled: () =>
      queryClient.invalidateQueries({ queryKey: ["interview-templates", companyId] }),
  });

  if (isError) {
    return (
      <p role="alert" className="text-sm text-destructive">
        Les modèles prêts à l&apos;emploi ne se chargent pas.
        <Button variant="link" className="ml-1 h-auto p-0" onClick={() => refetch()}>
          Réessayer
        </Button>
      </p>
    );
  }
  if (modeles.length === 0) return null;

  return (
    <Card>
      <CardHeader className="flex flex-col gap-3 space-y-0 sm:flex-row sm:items-start sm:justify-between">
        <div className="space-y-1">
          <CardTitle className="text-lg">Modèles prêts à l&apos;emploi</CardTitle>
          <CardDescription>
            Un clic pour les ajouter à votre société. Vous pourrez ensuite changer les questions.
          </CardDescription>
        </div>
        {modeles.length > 1 && (
          <Button
            variant="outline"
            size="sm"
            disabled={ajout.isPending}
            onClick={() => ajout.mutate(modeles.map((m) => m.cle))}
          >
            Tout ajouter
          </Button>
        )}
      </CardHeader>
      <CardContent>
        <ul className="divide-y">
          {modeles.map((modele) => {
            const enCours = ajout.isPending && ajout.variables?.includes(modele.cle);
            return (
              <li key={modele.cle} className="flex items-center justify-between gap-4 py-3">
                <div className="min-w-0">
                  <p className="text-sm font-medium">{modele.name}</p>
                  <p className="text-sm text-muted-foreground">
                    {modele.description} {modele.nb_questions} questions.
                  </p>
                </div>
                <Button
                  size="sm"
                  disabled={ajout.isPending}
                  onClick={() => ajout.mutate([modele.cle])}
                  aria-label={`Ajouter le modèle ${modele.name}`}
                >
                  {enCours ? (
                    <Loader2 className="mr-1 h-4 w-4 animate-spin" />
                  ) : (
                    <Plus className="mr-1 h-4 w-4" />
                  )}
                  Ajouter
                </Button>
              </li>
            );
          })}
        </ul>
      </CardContent>
    </Card>
  );
}
