// src/components/exports/ExportsRhTab.tsx
// Sous-onglet Exports RH - ÉTAPE 1

import { useState } from "react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Users, Calendar, Receipt, FileSpreadsheet, History } from "lucide-react";
import { ExportCommonModel } from "./ExportCommonModel";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { ExportHistoryModal } from "./ExportHistoryModal";
import { FicheIndividuelleDialog } from "@/features/employee-detail/components/FicheIndividuelleDialog";
import { EtatRecapitulatifDialog } from "@/features/payroll/components/EtatRecapitulatif";
import { moisDeLEtat } from "@/features/payroll/utils/etatRecapitulatif";
import { moisDePaieRetenu } from "@/features/payroll/utils/moisDePaie";

/** Le mois de paie retenu à l'écran de paie, sinon le mois en cours. */
function moisInitialDeLEtat(): string {
  const retenu = moisDePaieRetenu();
  if (retenu) return moisDeLEtat(retenu.year, retenu.month);
  const maintenant = new Date();
  return moisDeLEtat(maintenant.getFullYear(), maintenant.getMonth() + 1);
}

export function ExportsRhTab() {
  const [selectedExport, setSelectedExport] = useState<string | null>(null);
  const [historyModal, setHistoryModal] = useState<{ exportType: string; exportName: string } | null>(null);
  const [ficheOuverte, setFicheOuverte] = useState(false);
  const [etatOuvert, setEtatOuvert] = useState(false);

  // Mapping entre les IDs des cartes et les types d'export de l'API
  const exportTypeMapping: Record<string, string> = {
    "conges-absences": "conges_absences",
    "provision-cp": "provision_cp",
    "notes-frais": "notes_frais",
  };

  const exports = [
    {
      id: "conges-absences",
      name: "Congés payés / Absences",
      description: "Export des congés payés et absences pour analyse RH",
      icon: Calendar,
    },
    {
      id: "provision-cp",
      name: "Provision congés payés",
      description:
        "Valorisation en euros de la dette de congés payés à la fin du mois choisi, salarié par salarié",
      icon: Calendar,
    },
    {
      id: "notes-frais",
      name: "Notes de frais",
      description: "Export des notes de frais pour traitement comptable",
      icon: Receipt,
    },
  ];

  return (
    <div className="space-y-6">
      {/* Description */}
      <Card>
        <CardHeader>
          <CardTitle>Exports RH</CardTitle>
          <CardDescription>
            Extractions RH complètes et auditables pour analyse, reporting et transmission externe.
            Ces exports sont en lecture seule et ne modifient aucune donnée RH.
          </CardDescription>
        </CardHeader>
      </Card>

      {/* Liste des exports */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {exports.map((exportItem) => {
          const Icon = exportItem.icon;
          const exportType = exportTypeMapping[exportItem.id];
          return (
            <Card key={exportItem.id} className="relative">
              <CardHeader className="pb-3">
                <div className="flex items-start justify-between gap-3">
                  <div className="flex items-center gap-3 flex-1">
                    <div className="p-2 rounded-lg bg-primary/10">
                      <Icon className="h-5 w-5 text-primary" />
                    </div>
                    <CardTitle className="text-lg">{exportItem.name}</CardTitle>
                  </div>
                  {exportType && (
                    <Button
                      variant="ghost"
                      size="icon"
                      className="h-8 w-8 text-muted-foreground hover:text-foreground"
                      onClick={() => setHistoryModal({ exportType, exportName: exportItem.name })}
                      title="Voir l'historique"
                    >
                      <History className="h-4 w-4" />
                    </Button>
                  )}
                </div>
                <CardDescription className="mt-2">{exportItem.description}</CardDescription>
              </CardHeader>
              <CardContent>
                <Button
                  onClick={() => {
                    // Fermer le modal d'historique si ouvert
                    if (historyModal) {
                      setHistoryModal(null);
                    }
                    setSelectedExport(exportItem.id);
                  }}
                  className="w-full"
                >
                  Configurer
                </Button>
              </CardContent>
            </Card>
          );
        })}
      </div>

      {/* Éditions lues sur les bulletins : un fichier tout de suite, rien d'enregistré. */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        <Card>
          <CardHeader className="pb-3">
            <div className="flex items-center gap-3">
              <div className="p-2 rounded-lg bg-primary/10">
                <FileSpreadsheet className="h-5 w-5 text-primary" />
              </div>
              <CardTitle className="text-lg">Fiche individuelle d&apos;un salarié</CardTitle>
            </div>
            <CardDescription className="mt-2">
              Ses bulletins mois par mois sur 12 mois ou une période choisie : simple ou détaillée (bases, taux,
              montants de chaque cotisation), en Excel ou en PDF.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <Button onClick={() => setFicheOuverte(true)} className="w-full" data-testid="exports-fiche-individuelle">
              Choisir le salarié
            </Button>
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="pb-3">
            <div className="flex items-center gap-3">
              <div className="p-2 rounded-lg bg-primary/10">
                <Users className="h-5 w-5 text-primary" />
              </div>
              <CardTitle className="text-lg">État récapitulatif du mois</CardTitle>
            </div>
            <CardDescription className="mt-2">
              Tous les salariés du mois : heures, salaire de base, chaque prime, brut, cotisations, net et impôt,
              avec le total. Excel ou PDF.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <Button onClick={() => setEtatOuvert(true)} className="w-full" data-testid="exports-etat-recapitulatif">
              Choisir le mois
            </Button>
          </CardContent>
        </Card>
      </div>

      <FicheIndividuelleDialog open={ficheOuverte} onOpenChange={setFicheOuverte} />
      <EtatRecapitulatifDialog open={etatOuvert} onOpenChange={setEtatOuvert} moisInitial={moisInitialDeLEtat()} />

      {/* Modal d'export */}
      {selectedExport && (
        <Dialog open={!!selectedExport} onOpenChange={(open) => !open && setSelectedExport(null)}>
          <DialogContent className="max-w-4xl max-h-[90vh] overflow-y-auto">
            <ExportCommonModel
              exportType={selectedExport}
              exportDescription={exports.find(e => e.id === selectedExport)?.description || ""}
              onClose={() => setSelectedExport(null)}
            />
          </DialogContent>
        </Dialog>
      )}

      {/* Modal d'historique */}
      {historyModal && (
        <ExportHistoryModal
          open={!!historyModal}
          onOpenChange={(open) => !open && setHistoryModal(null)}
          exportType={historyModal.exportType}
          exportName={historyModal.exportName}
        />
      )}
    </div>
  );
}

