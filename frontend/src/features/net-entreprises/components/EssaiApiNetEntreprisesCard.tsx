// Carte « Essai de l'API net-entreprises » (environnement de test seulement).
// Dépose la DSN du mois en fichier d'essai sur l'environnement de test, lit les
// retours (accusé, conformité ou anomalies) et montre les taux PAS d'un retour 94
// sans jamais les appliquer. Le dépôt réel reste fermé.

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FlaskConical, Lock, RefreshCw, Send } from "lucide-react";
import {
  autoriserNouvelEssai,
  deposerDsnEssai,
  getEtatEssaiApi,
  getRetoursEssai,
  getTauxPasEssai,
  type DepotEssai,
  type RetourEssai,
  type RetoursEssai,
  type TauxPasEssai,
} from "@/api/netEntreprises";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useToast } from "@/hooks/use-toast";
import { dateDeLApi, libelleStatutRetour, moisParDefaut } from "../utils/essaiApi";

function messageErreur(e: unknown): string {
  const err = e as { response?: { data?: { detail?: string } }; message?: string };
  return err.response?.data?.detail ?? err.message ?? "Erreur inattendue.";
}

export function EssaiApiNetEntreprisesCard() {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [periode, setPeriode] = useState(moisParDefaut());
  const [depot, setDepot] = useState<DepotEssai | null>(null);
  const [retours, setRetours] = useState<RetoursEssai | null>(null);
  const [taux, setTaux] = useState<TauxPasEssai | null>(null);

  const { data: etat } = useQuery({
    queryKey: ["net-entreprises-essai-etat"],
    queryFn: getEtatEssaiApi,
  });

  const erreur = (e: unknown) => {
    queryClient.invalidateQueries({ queryKey: ["net-entreprises-essai-etat"] });
    toast({ title: "Essai net-entreprises", description: messageErreur(e), variant: "destructive" });
  };

  const deposer = useMutation({
    mutationFn: () => deposerDsnEssai(periode),
    onSuccess: (r) => {
      setDepot(r);
      setRetours(null);
      setTaux(null);
    },
    onError: erreur,
  });

  const lireRetours = useMutation({
    mutationFn: (idFlux: string) => getRetoursEssai(idFlux),
    onSuccess: setRetours,
    onError: erreur,
  });

  const lireTaux = useMutation({
    mutationFn: (r: RetourEssai) => getTauxPasEssai(r.url ?? ""),
    onSuccess: setTaux,
    onError: erreur,
  });

  const deverrouiller = useMutation({
    mutationFn: autoriserNouvelEssai,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["net-entreprises-essai-etat"] }),
    onError: erreur,
  });

  const simule = etat?.mode !== "reel";

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center gap-2">
          <FlaskConical className="h-5 w-5 text-primary" />
          <CardTitle className="text-lg">Essai de l&apos;API net-entreprises</CardTitle>
          <Badge variant={simule ? "secondary" : "default"}>
            {simule ? "Simulé" : "Environnement de test"}
          </Badge>
        </div>
        <CardDescription>
          Dépose la DSN du mois en fichier d&apos;essai sur l&apos;environnement de test de net-entreprises, puis lit ses
          retours. Rien ne part vers le site réel ; les taux PAS lus ne sont jamais appliqués.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {etat && (
          <p className={etat.verrouille ? "text-sm text-destructive" : "text-sm text-muted-foreground"}>
            {etat.message}
            {etat.siret_de_test_fin ? ` Compte de test : SIRET se terminant par ${etat.siret_de_test_fin}.` : ""}
          </p>
        )}

        {etat?.verrouille && (
          <div className="flex flex-wrap items-center gap-3 rounded-md border border-destructive/40 p-3">
            <Lock className="h-4 w-4 text-destructive" />
            <span className="text-sm">
              Vérifiez d&apos;abord le compte sur le site de test de net-entreprises : un nouvel échec peut le bloquer.
            </span>
            <Button variant="outline" size="sm" onClick={() => deverrouiller.mutate()} disabled={deverrouiller.isPending}>
              Compte vérifié : autoriser un nouvel essai
            </Button>
          </div>
        )}

        <div className="flex flex-wrap items-end gap-3">
          <div className="space-y-1">
            <Label htmlFor="essai-periode">Mois déclaré</Label>
            <Input
              id="essai-periode"
              type="month"
              value={periode}
              onChange={(e) => setPeriode(e.target.value)}
              className="w-44"
            />
          </div>
          <Button onClick={() => deposer.mutate()} disabled={!periode || deposer.isPending || etat?.verrouille}>
            <Send className="mr-2 h-4 w-4" />
            {deposer.isPending ? "Dépôt en cours…" : "Déposer la DSN d'essai"}
          </Button>
        </div>

        {depot && (
          <div className="space-y-2 rounded-md border p-3 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant={depot.accepte ? "default" : "destructive"}>
                {depot.accepte ? "Pris en charge" : "Rejeté"}
              </Badge>
              <span>{depot.message}</span>
            </div>
            {depot.id_flux && (
              <p>
                Identifiant du flux : <span className="font-mono">{depot.id_flux}</span>
              </p>
            )}
            {depot.rubriques_siret_changees > 0 && (
              <p className="text-muted-foreground">
                Déposée sous le SIRET du compte de test ({depot.rubriques_siret_changees} rubriques d&apos;identification
                changées).
              </p>
            )}
            {depot.id_flux && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => lireRetours.mutate(depot.id_flux as string)}
                disabled={lireRetours.isPending}
              >
                <RefreshCw className="mr-2 h-4 w-4" />
                Lire les retours
              </Button>
            )}
            {!depot.accepte && depot.reponse_brute && (
              <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded bg-muted p-2 text-xs">
                {depot.reponse_brute}
              </pre>
            )}
          </div>
        )}

        {retours && (
          <div className="space-y-2">
            {retours.message && <p className="text-sm text-muted-foreground">{retours.message}</p>}
            {retours.prochain_appel_apres && (
              <p className="text-xs text-muted-foreground">
                Prochaine lecture possible après : {retours.prochain_appel_apres}
              </p>
            )}
            {retours.retours.length > 0 && (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Retour</TableHead>
                    <TableHead>Résultat</TableHead>
                    <TableHead>Publié le</TableHead>
                    <TableHead />
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {retours.retours.map((r) => (
                    <TableRow key={`${r.id_flux}-${r.nature}-${r.id ?? ""}`}>
                      <TableCell>
                        {r.libelle_nature} <span className="text-muted-foreground">({r.nature})</span>
                      </TableCell>
                      <TableCell>{libelleStatutRetour(r.statut)}</TableCell>
                      <TableCell>{dateDeLApi(r.publication)}</TableCell>
                      <TableCell className="text-right">
                        {r.taux_pas && r.telechargeable && (
                          <Button variant="outline" size="sm" onClick={() => lireTaux.mutate(r)} disabled={lireTaux.isPending}>
                            Voir les taux
                          </Button>
                        )}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </div>
        )}

        {taux && (
          <div className="space-y-2 text-sm">
            <p className="text-muted-foreground">{taux.message}</p>
            {taux.apercu && (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Salarié</TableHead>
                    <TableHead className="text-right">Taux actuel</TableHead>
                    <TableHead className="text-right">Taux du retour</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {taux.apercu.lignes.map((l, i) => (
                    <TableRow key={`${l.employee_id ?? l.nom}-${i}`}>
                      <TableCell>
                        {l.prenom} {l.nom}
                        {!l.employee_id && <span className="text-muted-foreground"> (inconnu dans Martine)</span>}
                      </TableCell>
                      <TableCell className="text-right">{l.taux_actuel ?? "—"} %</TableCell>
                      <TableCell className="text-right">{l.taux_fichier ?? "—"} %</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export default EssaiApiNetEntreprisesCard;
