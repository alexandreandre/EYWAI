import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { CheckCheck, Loader2 } from 'lucide-react';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { getCompanySettings } from '@/api/company';
import { validerBulletinsPrets } from '@/api/payslips';
import { queryKeys } from '@/lib/queryKeys';
import { toast } from '@/hooks/use-toast';
import { ToastAction } from '@/components/ui/toast';
import { LIBELLE_EXPORTER_LA_PAIE, URL_EXPORTER_LA_PAIE } from '@/features/payroll/components/ExportPayrollButton';
import { LienVersLEcran } from '@/features/payroll/components/LienVersLEcran';
import { accord, pluriel } from '@/lib/pluriel';
import { showErrorToast } from '@/lib/errorMessages';
import {
  bulletinsAProposer,
  bulletinsChoisis,
  libelleBoutonValider,
  libelleEcartes,
  NOM_BULLETIN_INCONNU,
  resumeValidationGroupee,
  type BulletinEcarte,
  type RefusNomme,
} from '@/features/payroll/utils/validationGroupee';
import {
  dateDuJourAParis,
  jourDeMiseADisposition,
  textesRemiseDuLot,
} from '@/features/payroll/utils/remiseALaValidation';
import { deDevant } from '@/features/payroll/utils/elision';

type Props = {
  /** Bulletins prêts du mois : générés, à jour, sans alerte critique, non validés (un avertissement ne les retient pas). */
  idsPrets: string[];
  /** Bulletins écartés de la validation groupée, chacun avec sa raison (alerte critique, à recalculer…). */
  ecartes?: readonly BulletinEcarte[];
  /** Parmi les prêts, ceux qui portent un simple avertissement : validés aussi, à relire si besoin. */
  nbAvecAvertissement?: number;
  /** Nom du salarié de chaque bulletin du mois, pour nommer les refus. */
  nomParBulletin: Readonly<Record<string, string>>;
  companyId: string | null | undefined;
  titreMois: string;
  /** Mois de paie du lot : la remise se compte depuis le mois suivant. */
  annee: number;
  mois: number;
  /** Bulletins de sortie parmi les prêts : remis dès leur validation. */
  idsSortie?: readonly string[];
  /** Mois précédent à recalculer pour certains salariés : dit sans bloquer. */
  avertissement?: string | null;
  disabled?: boolean;
  /** Pourquoi le bouton est grisé quand `disabled` (ex. calcul en cours). */
  raisonDesactive?: string | null;
  /** Pourquoi rien n'est prêt (« 2 à revoir, 1 à générer ») : le bouton reste visible, grisé. */
  raisonRienAValider?: string | null;
  /** Recharge les bulletins du mois, réussite ou échec. */
  onTermine: () => Promise<void> | void;
};

/** Bouton « Valider les bulletins prêts (n) », sa confirmation et le récapitulatif des refus. */
export function ValiderBulletinsPrets({
  idsPrets,
  ecartes = [],
  nbAvecAvertissement = 0,
  nomParBulletin,
  companyId,
  titreMois,
  annee,
  mois,
  idsSortie = [],
  avertissement = null,
  disabled = false,
  raisonDesactive = null,
  raisonRienAValider = null,
  onTermine,
}: Props) {
  const navigate = useNavigate();
  const [confirmation, setConfirmation] = useState(false);
  const [voirEcartes, setVoirEcartes] = useState(false);
  // Décochés dans la confirmation : laissés en brouillon, cette fois seulement.
  const [laisses, setLaisses] = useState<ReadonlySet<string>>(() => new Set());
  const [recherche, setRecherche] = useState('');
  const [enCours, setEnCours] = useState(false);
  const [recap, setRecap] = useState<{
    titre: string;
    refus: RefusNomme[];
    valides: string[];
    /** Quand les validés seront visibles, dit au moment de la validation. */
    remise: string[];
  } | null>(null);

  // Le jour de remise réglé par la société (onglet « Paramètres paie ») ; illisible,
  // la fenêtre ne promet aucune date.
  const reglages = useQuery({
    queryKey: queryKeys.companySettings(companyId ?? undefined),
    queryFn: getCompanySettings,
    enabled: Boolean(companyId),
  });
  const jour = reglages.data ? jourDeMiseADisposition(reglages.data.settings) : null;
  const nomsSortie = (ids: readonly string[]) =>
    ids.filter((id) => idsSortie.includes(id)).map((id) => nomParBulletin[id] ?? 'un salarié');
  // Validés aujourd'hui (jour de Paris) : la même date que celle du serveur.
  const textesDuLot = (ids: readonly string[]) =>
    textesRemiseDuLot({
      annee,
      mois,
      jour,
      aujourdhui: dateDuJourAParis(),
      nombre: ids.length,
      sorties: nomsSortie(ids),
    });
  const lignesDuLot = (ids: readonly string[]) => {
    const textes = textesDuLot(ids);
    return [textes.phrase, textes.ligneSortie].filter((t): t is string => Boolean(t));
  };
  const choisis = useMemo(() => bulletinsChoisis(idsPrets, laisses), [idsPrets, laisses]);
  const proposes = useMemo(
    () => bulletinsAProposer(idsPrets, nomParBulletin, recherche),
    [idsPrets, nomParBulletin, recherche]
  );
  const cocher = (id: string, coche: boolean) =>
    setLaisses((avant) => {
      const apres = new Set(avant);
      if (coche) apres.delete(id);
      else apres.add(id);
      return apres;
    });
  const textesConfirmation = textesDuLot(choisis);

  const rienAValider = idsPrets.length === 0 && !enCours;
  // Le bouton ne disparaît plus : grisé, il dit pourquoi (jamais d'état silencieux).
  // Pendant un calcul, la raison est le calcul (les lignes en cours compteraient
  // sinon comme « à générer »).
  const raison = enCours
    ? null
    : disabled && raisonDesactive
      ? raisonDesactive
      : rienAValider
        ? (raisonRienAValider ?? 'Aucun bulletin prêt à valider.')
        : null;

  const valider = async () => {
    setConfirmation(false);
    setEnCours(true);
    try {
      const resultat = await validerBulletinsPrets(choisis, companyId);
      const resume = resumeValidationGroupee(resultat, nomParBulletin);
      const remise = lignesDuLot(resultat.valides);
      if (resume.refus.length > 0) {
        setRecap({ ...resume, remise });
      } else {
        // Rappel : une fois validée, la paie s'exporte (retour d'Elsa du 26/12).
        toast({
          title: resume.titre,
          description: [remise.length > 0 ? [`${titreMois} :`, ...remise].join(' ') : '', 'Il reste à déclarer, payer et exporter.']
            .filter(Boolean)
            .join(' '),
          action:
            resultat.valides.length > 0 ? (
              <ToastAction altText={LIBELLE_EXPORTER_LA_PAIE} onClick={() => navigate(URL_EXPORTER_LA_PAIE)}>
                {LIBELLE_EXPORTER_LA_PAIE}
              </ToastAction>
            ) : undefined,
        });
      }
    } catch (error) {
      showErrorToast(error, {
        title: 'Validation interrompue',
        fallback:
          'La validation n’a pas abouti. La liste est rechargée : les bulletins qui portent « Validé » le sont, relancez pour les autres.',
      });
    } finally {
      await onTermine();
      setEnCours(false);
    }
  };

  return (
    <>
      <Button
        size="sm"
        className="gap-1.5 bg-primary text-primary-foreground hover:bg-primary/90"
        disabled={disabled || enCours || rienAValider}
        aria-describedby={raison ? 'valider-bulletins-prets-raison' : undefined}
        onClick={() => {
          setLaisses(new Set());
          setRecherche('');
          setConfirmation(true);
          void reglages.refetch();
        }}
        data-testid="valider-bulletins-prets"
      >
        {enCours ? (
          <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden />
        ) : (
          <CheckCheck className="h-3.5 w-3.5" aria-hidden />
        )}
        {enCours ? 'Validation en cours…' : libelleBoutonValider(idsPrets.length)}
      </Button>
      {raison ? (
        <p
          id="valider-bulletins-prets-raison"
          className="text-xs text-muted-foreground"
          data-testid="valider-bulletins-prets-raison"
        >
          {raison}
        </p>
      ) : null}
      {ecartes.length > 0 ? (
        <Button
          size="sm"
          variant="link"
          className="h-auto px-0 text-xs text-amber-700"
          onClick={() => setVoirEcartes(true)}
          data-testid="bulletins-ecartes-voir"
        >
          {libelleEcartes(ecartes.length)}
        </Button>
      ) : null}

      <AlertDialog open={confirmation} onOpenChange={setConfirmation}>
        <AlertDialogContent className="max-h-[90vh] overflow-y-auto">
          <AlertDialogHeader>
            <AlertDialogTitle>
              Valider {pluriel(choisis.length, 'bulletin')}{' '}
              {deDevant(titreMois.charAt(0).toLowerCase() + titreMois.slice(1))} ?
            </AlertDialogTitle>
            <AlertDialogDescription>
              Ce sont les bulletins générés, à jour et sans alerte critique. Un simple
              avertissement ne retient pas un bulletin.
            </AlertDialogDescription>
            <div className="space-y-2 rounded-md border p-3 text-left" data-testid="validation-choix">
              <p className="text-sm font-medium">
                Décochez un salarié pour laisser son bulletin en brouillon.
              </p>
              {idsPrets.length > 6 ? (
                <Input
                  value={recherche}
                  onChange={(e) => setRecherche(e.target.value)}
                  placeholder="Rechercher un salarié…"
                  aria-label="Rechercher un salarié"
                />
              ) : null}
              <ul className="max-h-44 space-y-1.5 overflow-y-auto text-sm">
                {proposes.map(({ id, nom }) => (
                  <li key={id} className="flex items-center gap-2">
                    <Checkbox
                      id={`valider-${id}`}
                      checked={!laisses.has(id)}
                      onCheckedChange={(v) => cocher(id, v === true)}
                    />
                    <label htmlFor={`valider-${id}`} className="cursor-pointer">
                      {nom}
                    </label>
                  </li>
                ))}
                {proposes.length === 0 ? (
                  <li className="text-muted-foreground">Aucun bulletin prêt à ce nom.</li>
                ) : null}
              </ul>
              {choisis.length < idsPrets.length ? (
                <p className="text-sm font-medium text-amber-700" data-testid="validation-laisses">
                  {`${pluriel(idsPrets.length - choisis.length, 'bulletin')} ${accord(idsPrets.length - choisis.length, 'laissé')} en brouillon : `}
                  {idsPrets
                    .filter((id) => laisses.has(id))
                    .map((id) => nomParBulletin[id] ?? NOM_BULLETIN_INCONNU)
                    .join(', ')}
                </p>
              ) : null}
            </div>
            {nbAvecAvertissement > 0 ? (
              <p className="text-sm" data-testid="validation-avec-avertissement">
                Dont {pluriel(nbAvecAvertissement, 'bulletin')} avec un avertissement (filtre « À
                revoir ») : relisez-{nbAvecAvertissement > 1 ? 'les' : 'le'} avant si besoin.
              </p>
            ) : null}
            {ecartes.length > 0 ? (
              <div className="space-y-1 text-sm" data-testid="validation-ecartes">
                <p className="font-medium">
                  {`${pluriel(ecartes.length, 'bulletin')} ${accord(ecartes.length, 'écarté')}, ${accord(ecartes.length, 'laissé')} en brouillon :`}
                </p>
                <ul className="max-h-40 space-y-1 overflow-y-auto text-xs">
                  {ecartes.map((e) => (
                    <li key={e.payslipId}>
                      <span className="font-medium">{e.nom}</span> : {e.raison}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
            {textesConfirmation.phrase ? (
              <p className="text-sm font-medium" data-testid="validation-remise">
                {textesConfirmation.phrase}
              </p>
            ) : null}
            {textesConfirmation.ligneSortie ? (
              <p className="text-sm" data-testid="validation-remise-sortie">
                {textesConfirmation.ligneSortie}
              </p>
            ) : null}
            {avertissement ? (
              <p className="text-sm text-amber-700" data-testid="validation-mois-precedent">
                {avertissement}
              </p>
            ) : null}
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Annuler</AlertDialogCancel>
            <AlertDialogAction disabled={choisis.length === 0} onClick={() => void valider()}>
              {choisis.length === 0 ? 'Valider' : `Valider ${pluriel(choisis.length, 'bulletin')}`}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <Dialog open={voirEcartes} onOpenChange={setVoirEcartes}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>
              {pluriel(ecartes.length, 'bulletin')} {accord(ecartes.length, 'écarté')} de la
              validation groupée
            </DialogTitle>
            <DialogDescription>
              Un simple avertissement ne retient pas un bulletin ; ceux-ci ont une raison plus
              forte. Ouvrez chacun, réglez ce qui est dit, puis validez-le depuis son écran.
            </DialogDescription>
          </DialogHeader>
          <ul className="max-h-[50vh] space-y-2 overflow-y-auto text-sm" data-testid="bulletins-ecartes">
            {ecartes.map((e) => (
              <li key={e.payslipId} className="rounded-md border px-3 py-2">
                <div className="flex items-start justify-between gap-2">
                  <span className="font-medium">{e.nom}</span>
                  <Link
                    to={`/payslips/${e.payslipId}/edit`}
                    className="shrink-0 text-xs font-medium text-primary hover:underline"
                  >
                    Ouvrir le bulletin
                  </Link>
                </div>
                <p className="text-xs text-muted-foreground">
                  {e.raison} <LienVersLEcran lien={e.lien ?? null} />
                </p>
              </li>
            ))}
          </ul>
          <DialogFooter>
            <Button variant="outline" onClick={() => setVoirEcartes(false)}>
              Fermer
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={recap !== null} onOpenChange={(open) => !open && setRecap(null)}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>{recap?.titre}</DialogTitle>
            <DialogDescription>
              Ces bulletins ne sont pas validés. Ouvrez chacun, réglez ce qui est dit, puis
              validez-le depuis son écran.
            </DialogDescription>
          </DialogHeader>
          <ul className="max-h-[50vh] space-y-2 overflow-y-auto text-sm" data-testid="refus-validation">
            {recap?.refus.map((r) => (
              <li key={r.payslipId} className="rounded-md border px-3 py-2">
                <div className="flex items-start justify-between gap-2">
                  <span className="font-medium">{r.nom}</span>
                  <Link
                    to={`/payslips/${r.payslipId}/edit`}
                    className="shrink-0 text-xs font-medium text-primary hover:underline"
                  >
                    Ouvrir le bulletin
                  </Link>
                </div>
                <p className="text-xs text-muted-foreground">{r.raison}</p>
              </li>
            ))}
          </ul>
          {recap && recap.valides.length > 0 ? (
            <div className="space-y-1 text-sm" data-testid="valides-validation">
              <p className="font-medium">
                {pluriel(recap.valides.length, 'bulletin')} {accord(recap.valides.length, 'validé')}
              </p>
              <p className="text-xs text-muted-foreground">{recap.valides.join(', ')}</p>
              {recap.remise.map((t) => (
                <p key={t} className="text-xs" data-testid="valides-remise">
                  {t}
                </p>
              ))}
            </div>
          ) : null}
          <DialogFooter>
            {recap && recap.valides.length > 0 ? (
              <Button asChild data-testid="recap-exporter-la-paie">
                <Link to={URL_EXPORTER_LA_PAIE}>{LIBELLE_EXPORTER_LA_PAIE}</Link>
              </Button>
            ) : null}
            <Button variant="outline" onClick={() => setRecap(null)}>
              Fermer
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
