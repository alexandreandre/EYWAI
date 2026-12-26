import { useEffect, useState } from 'react';
import { AlarmClock, Loader2 } from 'lucide-react';
import { patchCompanyDetails, type CompanyDetails } from '@/api/company';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import { useToast } from '@/hooks/use-toast';
import { getUserErrorMessage } from '@/lib/errorMessages';
import {
  JOURS_SEMAINE,
  reglageDepuis,
  saisieDepuis,
  type SaisieArrondi,
} from '@/features/company/lib/arrondiPointages';

/** Arrondi des arrivées et des départs des relevés importés (demande d'Elsa, 03/12). */
export default function ArrondiPointagesCard({
  company,
  canEdit,
  onSaved,
}: {
  company: CompanyDetails;
  canEdit: boolean;
  onSaved?: () => void;
}) {
  const { toast } = useToast();
  const enregistre = company.settings?.arrondi_pointages;
  const [saisie, setSaisie] = useState<SaisieArrondi>(() => saisieDepuis(enregistre));
  const [erreur, setErreur] = useState<string | null>(null);
  const [enCours, setEnCours] = useState(false);

  useEffect(() => {
    setSaisie(saisieDepuis(enregistre));
    setErreur(null);
  }, [enregistre]);

  const changer = (change: Partial<SaisieArrondi>) => {
    setSaisie((avant) => ({ ...avant, ...change }));
    setErreur(null);
  };

  const enregistrer = async () => {
    const lu = reglageDepuis(saisie);
    if ('refus' in lu) {
      setErreur(lu.refus);
      return;
    }
    setEnCours(true);
    try {
      await patchCompanyDetails({ arrondi_pointages: lu.reglage });
      toast({
        title: 'Enregistré',
        description: lu.reglage?.actif
          ? 'Les prochains relevés importés seront arrondis. Les jours déjà au calendrier ne changent pas.'
          : 'Les relevés importés gardent leurs heures.',
      });
      onSaved?.();
    } catch (e) {
      setErreur(getUserErrorMessage(e, 'Rien n’a été enregistré. Réessayez.'));
    } finally {
      setEnCours(false);
    }
  };

  return (
    <Card data-testid="arrondi-pointages">
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <AlarmClock className="h-4 w-4 text-muted-foreground" />
          Arrondi des pointages importés
        </CardTitle>
        <CardDescription>
          À l&apos;enregistrement d&apos;un relevé, l&apos;arrivée va à l&apos;heure de début du poste et le départ
          est arrondi vers le bas, à 2 minutes près (11 h 59 compte 12 h). Les heures pointées restent au calendrier, les heures arrondies dessous ; ce
          sont elles qui comptent.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex items-center gap-2">
          <Switch
            id="arrondi-actif"
            checked={saisie.actif}
            disabled={!canEdit}
            onCheckedChange={(actif) => changer({ actif })}
          />
          <Label htmlFor="arrondi-actif">Arrondir les relevés importés</Label>
        </div>

        {saisie.actif && (
          <>
            <div className="space-y-1">
              <Label htmlFor="arrondi-debuts">Heures de début possibles</Label>
              <Input
                id="arrondi-debuts"
                value={saisie.debuts}
                disabled={!canEdit}
                placeholder="ex. 04:00, 06:00, 07:00"
                onChange={(e) => changer({ debuts: e.target.value })}
              />
              <p className="text-xs text-muted-foreground">
                Une arrivée à moins de 20 min avant un début va à ce début ; après lui, elle est en retard et
                compte depuis lui. Le début prévu au planning du salarié l&apos;emporte quand il est proche.
              </p>
            </div>

            <div className="flex items-start gap-2">
              <Switch
                id="arrondi-avance"
                checked={saisie.avanceEnHeuresSup}
                disabled={!canEdit}
                onCheckedChange={(avanceEnHeuresSup) => changer({ avanceEnHeuresSup })}
              />
              <div className="space-y-0.5">
                <Label htmlFor="arrondi-avance">Compter une arrivée en avance en heures sup</Label>
                <p className="text-xs text-muted-foreground">
                  À partir de 20 min avant le poste (jusqu&apos;à 2 h), les heures comptent depuis l&apos;arrivée,
                  au pas du départ : 5 h 30 pour un poste de 6 h 30 donne 1 h de plus. Sans cette case,
                  l&apos;arrivée va au début du poste. Un rattrapage de récupération se corrige à la main.
                </p>
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div className="space-y-1">
                <Label htmlFor="arrondi-seuil">En retard à partir de plus de (minutes)</Label>
                <Input
                  id="arrondi-seuil"
                  inputMode="numeric"
                  className="max-w-[8rem]"
                  value={saisie.seuilRetard}
                  disabled={!canEdit}
                  onChange={(e) => changer({ seuilRetard: e.target.value })}
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="arrondi-pas">Départ arrondi vers le bas</Label>
                <select
                  id="arrondi-pas"
                  className="block h-10 w-full max-w-xs rounded-md border bg-background px-3 text-sm"
                  value={saisie.pasDepart}
                  disabled={!canEdit}
                  onChange={(e) => changer({ pasDepart: e.target.value })}
                >
                  <option value="15">au quart d&apos;heure</option>
                  <option value="30">à la demi-heure</option>
                  <option value="60">à l&apos;heure</option>
                </select>
                <p className="text-xs text-muted-foreground">
                  Un départ avant la fin du poste n&apos;est pas arrondi. À 2 minutes près, il compte pour
                  l&apos;heure pile ou la fin du poste : 11 h 59 compte 12 h.
                </p>
              </div>
            </div>

            <div className="space-y-2">
              <Label>Pause non payée et heures de début, jour par jour</Label>
              <p className="text-xs text-muted-foreground">
                La pause remplace celle du relevé ; elle n&apos;est pas retirée d&apos;une présence de 6 h ou moins.
                Sans heure de début propre à un jour, la liste ci-dessus vaut.
              </p>
              <div className="grid gap-2">
                {JOURS_SEMAINE.map((jour) => (
                  <div key={jour} className="flex flex-wrap items-center gap-2 text-sm">
                    <span className="w-24 capitalize">{jour}</span>
                    <Input
                      aria-label={`Pause du ${jour}, en minutes`}
                      inputMode="numeric"
                      className="w-20"
                      placeholder="0"
                      value={saisie.pauses[jour] ?? ''}
                      disabled={!canEdit}
                      onChange={(e) => changer({ pauses: { ...saisie.pauses, [jour]: e.target.value } })}
                    />
                    <span className="text-muted-foreground">min de pause</span>
                    <Input
                      aria-label={`Heures de début du ${jour}`}
                      className="w-48"
                      placeholder="débuts (facultatif)"
                      value={saisie.debutsParJour[jour] ?? ''}
                      disabled={!canEdit}
                      onChange={(e) =>
                        changer({ debutsParJour: { ...saisie.debutsParJour, [jour]: e.target.value } })
                      }
                    />
                  </div>
                ))}
              </div>
            </div>

            <p className="text-xs text-muted-foreground">
              Un retard s&apos;affiche au calendrier. Pour qu&apos;il fasse perdre une prime, cochez « Un retard fait
              perdre la prime » sur sa règle, dans Variables de paie.
            </p>
          </>
        )}

        {erreur && (
          <p role="alert" className="text-sm font-medium text-destructive">
            {erreur}
          </p>
        )}
        {canEdit && (
          <Button type="button" size="sm" disabled={enCours} onClick={() => void enregistrer()}>
            {enCours && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
            Enregistrer
          </Button>
        )}
      </CardContent>
    </Card>
  );
}
