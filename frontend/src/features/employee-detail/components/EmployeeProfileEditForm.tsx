import { avertissementNir } from '@/lib/nir';
import { PcsEseField } from '@/features/pcs-ese/PcsEseField';
import type { ChangementPcs } from '@/features/pcs-ese/pcsEse';
import { Loader2 } from 'lucide-react';
import { libelleClassification, valeurDuChoix } from '@/features/employees/utils/classificationConventionnelle';
import { aideCodeDsn } from './aideCodesDsn';
import { brutAvantRepriseUtile } from './brutAvantReprise';
import type { Control } from 'react-hook-form';
import { useFormState, useWatch } from 'react-hook-form';
import { avertissementNaissanceDsn } from '@/features/employees/utils/avertissementNaissanceDsn';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';

import { getJeiSettings } from '@/api/jeiSettings';
import { listPayrollVariableRules } from '@/api/payrollVariables';
import { useActiveCompanyId } from '@/hooks/queries/useCompanyId';

import type { CompanyCollectiveAgreementWithDetails, ClassificationConventionnelle } from '@/api/collectiveAgreements';
import type { MutuelleType } from '@/api/mutuelleTypes';
import type { Team } from '@/api/teams';
import { Checkbox } from '@/components/ui/checkbox';
import {
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '@/components/ui/form';
import { Input } from '@/components/ui/input';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import {
  normalizeNir,
  tempsDeTravailDifferent,
} from '@/features/employee-detail/components/employeeProfileFormUtils';
import type { EmployeeProfileEditFormValues } from '@/features/employee-detail/components/employeeProfileEditSchema';
import { queryKeys } from '@/lib/queryKeys';
import { MutuelleSelectionField } from '@/components/mutuelle/MutuelleSelectionField';
import { DispenseMutuelleFields } from '@/features/employee-detail/components/DispenseMutuelleFields';
import { RetraiteProgressiveFields } from '@/features/employee-detail/components/RetraiteProgressiveFields';
import { AIDE_INDEMNITE_TRAJET, LIBELLE_INDEMNITE_TRAJET } from '@/features/company/lib/reglesVariables';
import {
  filterMutuellesForEmployee,
} from '@/lib/mutuelleUtils';
import { PrevoyanceAffiliationFields } from '@/features/employees/components/PrevoyanceAffiliationFields';
import type { FichePrevoyance } from '@/features/employees/utils/formulesPrevoyance';
import { AvertissementIban } from '@/components/employees/AvertissementIban';
import { CodePostalVilleFields } from '@/components/employees/CodePostalVilleFields';
import { EmployeeContractConfigFormFields } from '@/features/employees/components/EmployeeContractConfigFields';
import { getCollectiveAgreementLabel } from '@/lib/employeeDisplayUtils';
import {
  avertissementConventionDeLaFiche,
  conventionHorsListe,
  LIBELLE_CONVENTION_HORS_LISTE,
} from '@/lib/companyCollectiveAgreementUtils';
import { BrutPourDureeHint } from '@/components/employees/BrutPourDureeHint';
import { useMajorationHs } from "@/hooks/queries/useMajorationHs";
import { texteMajoration } from "@/lib/brutDureeHebdo";
import { ChangerSalaire } from '@/features/employee-detail/components/ChangerSalaire';
import { avertissementSalaireNonDate } from '@/features/employee-detail/components/salaireDate';
import { Switch } from '@/components/ui/switch';
import { isApprentissageContract, isCddContract } from '@/constants/contracts';
import {
  MOTIFS_RECOURS_CDD,
  NIVEAUX_DIPLOME_PREPARE,
  type CodeDsn,
} from '@/constants/dsnFiche';
import {
  libelleStatutTitre,
  type TitreSejourConnu,
} from '@/features/employee-detail/components/libelleTitreSejour';

interface EmployeeProfileEditFormProps {
  control: Control<EmployeeProfileEditFormValues>;
  companyAgreements: CompanyCollectiveAgreementWithDetails[];
  classificationsCc: ClassificationConventionnelle[];
  activeTeams: Team[];
  availableMutuelles: MutuelleType[];
  loadingMutuelles: boolean;
  companyOrganismeLabel?: string | null;
  payrollFocus?: boolean;
  /** Historique de salaire présent : le salaire se change avec une date d'effet. */
  salaireVerrouille?: boolean;
  /** Le salaire daté dans le futur, dit dans la rubrique « Rémunération ». */
  salairePlanifie?: string | null;
  employeeId?: string;
  /** Statut déjà calculé par le serveur. La fiche ne le recalcule pas. */
  titreSejour?: TitreSejourConnu | null;
  /** Ancien code PCS-ESE noté par le serveur, déclaré dans la prochaine DSN. */
  changementPcs?: ChangementPcs | null;
  /** Classification et spécificités de la fiche : la catégorie de prévoyance du serveur. */
  fichePrevoyance?: Pick<FichePrevoyance, 'classification_conventionnelle' | 'specificites_paie'>;
}

function SectionTitle({ children }: { children: React.ReactNode }) {
  return (
    <h3 className="border-b pb-2 text-sm font-semibold text-foreground">{children}</h3>
  );
}

const NON_RENSEIGNE = '__none__';

/** Liste déroulante d'un code DSN : le libellé à l'écran, le code enregistré. */
function CodeDsnSelectField({
  control,
  name,
  label,
  codes,
}: {
  control: Control<EmployeeProfileEditFormValues>;
  name:
    | 'specificites_paie.dsn_reprise.motif_recours'
    | 'specificites_paie.dsn_reprise.niveau_diplome_prepare';
  label: string;
  codes: readonly CodeDsn[];
}) {
  return (
    <FormField
      control={control}
      name={name}
      render={({ field }) => (
        <FormItem>
          <FormLabel>{label}</FormLabel>
          <Select
            onValueChange={(v) => field.onChange(v === NON_RENSEIGNE ? '' : v)}
            value={field.value || NON_RENSEIGNE}
          >
            <FormControl>
              <SelectTrigger><SelectValue placeholder="Non renseigné" /></SelectTrigger>
            </FormControl>
            <SelectContent>
              <SelectItem value={NON_RENSEIGNE}>Non renseigné</SelectItem>
              {codes.map((c) => (
                <SelectItem key={c.code} value={c.code}>{c.libelle}</SelectItem>
              ))}
            </SelectContent>
          </Select>
          <p className="text-xs text-muted-foreground">{aideCodeDsn(name)}</p>
          <FormMessage />
        </FormItem>
      )}
    />
  );
}

export function EmployeeProfileEditForm({
  control,
  companyAgreements,
  classificationsCc,
  activeTeams,
  availableMutuelles,
  loadingMutuelles,
  companyOrganismeLabel,
  payrollFocus = false,
  salaireVerrouille = false,
  salairePlanifie = null,
  employeeId,
  titreSejour = null,
  changementPcs = null,
  fichePrevoyance,
}: EmployeeProfileEditFormProps) {
  const majorationHs = useMajorationHs();
  const statut = useWatch({ control, name: 'statut' });
  const poste = useWatch({ control, name: 'job_title' });
  const lieuNaissance = useWatch({ control, name: 'lieu_naissance' });
  const nationalite = useWatch({ control, name: 'nationalite' });
  const avertissementNaissance = avertissementNaissanceDsn({ lieu_naissance: lieuNaissance, nationalite });
  const contractType = useWatch({ control, name: 'contract_type' });
  const diplomePrepare = useWatch({ control, name: 'specificites_paie.dsn_reprise.niveau_diplome_prepare' });
  const dateEntree = useWatch({ control, name: 'hire_date' });
  const dateFinContrat = useWatch({ control, name: 'contract_end_date' });
  const isForfaitJour = useWatch({ control, name: 'is_forfait_jour' });
  const joursForfaitSaisis = useWatch({ control, name: 'specificites_paie.forfait_annual_days' });
  const salaireBase = useWatch({ control, name: 'salaire_de_base.valeur' });
  const modePaiement = useWatch({ control, name: 'salary_payment_method' });
  // Le salaire de la fiche à l'ouverture : ce que le champ direct remplacerait.
  const { defaultValues: valeursInitiales } = useFormState({ control });
  const salaireInitial = Number(valeursInitiales?.salaire_de_base?.valeur) || null;
  const dureeHebdo = useWatch({ control, name: 'duree_hebdomadaire' });
  const tempsPartiel = useWatch({ control, name: 'is_temps_partiel' });
  // Horaire daté : le temps de travail change, la date d'effet s'affiche.
  const tempsDeTravailModifie =
    Boolean(Number(valeursInitiales?.duree_hebdomadaire)) &&
    tempsDeTravailDifferent(
      {
        duree_hebdomadaire: dureeHebdo,
        is_temps_partiel: tempsPartiel,
        is_forfait_jour: isForfaitJour,
        specificites_paie: { forfait_annual_days: joursForfaitSaisis },
      },
      valeursInitiales ?? {},
    );
  const salaireBaseA35h = useWatch({ control, name: 'specificites_paie.salaire_hors_hs_structurelles' });
  const selectedCcId = useWatch({ control, name: 'collective_agreement_id' });
  const isResidencePermit = useWatch({ control, name: 'is_subject_to_residence_permit' });
  const statutTitre = libelleStatutTitre(titreSejour ?? {});
  const filteredMutuelles = filterMutuellesForEmployee(availableMutuelles, statut);
  const mutuelleIdsChoisies =
    useWatch({ control, name: 'specificites_paie.mutuelle.mutuelle_type_ids' }) ?? [];
  const companyId = useActiveCompanyId();
  const { data: jeiSettings } = useQuery({
    queryKey: ['jei-settings', companyId],
    queryFn: getJeiSettings,
    enabled: Boolean(companyId),
  });
  const companyJeiActive = Boolean(jeiSettings?.jei_enabled);
  const { data: payrollRules = [] } = useQuery({
    queryKey: queryKeys.payrollVariableRules(companyId ?? ''),
    queryFn: listPayrollVariableRules,
    enabled: Boolean(companyId),
  });
  const showDeplacementAstreinte = payrollRules.some(
    (r) => r.enabled && r.rule_type === 'per_astreinte_weekend_km',
  );
  const deplacementAstreinteEnabled = useWatch({
    control,
    name: 'specificites_paie.deplacement_astreinte.enabled',
  });

  return (
    <div className="space-y-8">
      <section className="space-y-3">
        <SectionTitle>Identité</SectionTitle>
        <div className="grid gap-3 sm:grid-cols-2">
          <FormField
            control={control}
            name="first_name"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Prénom</FormLabel>
                <FormControl><Input {...field} /></FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
          <FormField
            control={control}
            name="last_name"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Nom de naissance</FormLabel>
                <FormControl><Input {...field} /></FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
          <FormField
            control={control}
            name="nom_usage"
            render={({ field }) => (
              <FormItem className="sm:col-span-2">
                <FormLabel>Nom d&apos;usage (facultatif)</FormLabel>
                <FormControl><Input {...field} value={field.value ?? ''} placeholder="Ex. nom marital" /></FormControl>
                <p className="text-xs text-muted-foreground">
                  Rempli, c&apos;est ce nom qui s&apos;affiche dans Martine et sur le bulletin. La DSN déclare les
                  deux noms.
                </p>
                <FormMessage />
              </FormItem>
            )}
          />
          <FormField
            control={control}
            name="email"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Email</FormLabel>
                <FormControl><Input {...field} type="email" /></FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
          <FormField
            control={control}
            name="phone_number"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Téléphone</FormLabel>
                <FormControl><Input {...field} type="tel" /></FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
          <FormField
            control={control}
            name="nir"
            render={({ field }) => (
              <FormItem className="sm:col-span-2">
                <FormLabel>N° de sécurité sociale</FormLabel>
                <FormControl>
                  <Input
                    {...field}
                    inputMode="numeric"
                    maxLength={15}
                    onChange={(e) => field.onChange(normalizeNir(e.target.value))}
                  />
                </FormControl>
                {avertissementNir(field.value) && (
                  <p className="text-xs text-amber-700">{avertissementNir(field.value)}</p>
                )}
                <FormMessage />
              </FormItem>
            )}
          />
          <FormField
            control={control}
            name="date_naissance"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Date de naissance</FormLabel>
                <FormControl><Input {...field} type="date" /></FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
          <FormField
            control={control}
            name="lieu_naissance"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Lieu de naissance</FormLabel>
                <FormControl><Input {...field} /></FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
          <FormField
            control={control}
            name="nationalite"
            render={({ field }) => (
              <FormItem className="sm:col-span-2">
                <FormLabel>Nationalité</FormLabel>
                <FormControl><Input {...field} /></FormControl>
                {avertissementNaissance && (
                  <p className="text-xs text-amber-700 dark:text-amber-400">{avertissementNaissance}</p>
                )}
                <FormMessage />
              </FormItem>
            )}
          />
        </div>
      </section>

      <section className="space-y-3">
        <SectionTitle>Adresse &amp; RIB</SectionTitle>
        <div className="grid gap-3 sm:grid-cols-2">
          <FormField
            control={control}
            name="adresse.rue"
            render={({ field }) => (
              <FormItem className="sm:col-span-2">
                <FormLabel>Rue</FormLabel>
                <FormControl><Input {...field} /></FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
          <CodePostalVilleFields />
          <FormField
            control={control}
            name="salary_payment_method"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Mode de paiement du salaire</FormLabel>
                <Select onValueChange={field.onChange} value={field.value ?? 'virement'}>
                  <FormControl>
                    <SelectTrigger>
                      <SelectValue placeholder="Choisir" />
                    </SelectTrigger>
                  </FormControl>
                  <SelectContent>
                    <SelectItem value="virement">Virement</SelectItem>
                    <SelectItem value="cheque">Chèque</SelectItem>
                    <SelectItem value="especes">Espèces</SelectItem>
                  </SelectContent>
                </Select>
                <FormMessage />
              </FormItem>
            )}
          />
          <FormField
            control={control}
            name="coordonnees_bancaires.iban"
            render={({ field }) => (
              <FormItem className="sm:col-span-2">
                <FormLabel>IBAN</FormLabel>
                <FormControl><Input {...field} /></FormControl>
                <FormMessage />
                <AvertissementIban iban={field.value} modePaiement={modePaiement} />
              </FormItem>
            )}
          />
          <FormField
            control={control}
            name="coordonnees_bancaires.bic"
            render={({ field }) => (
              <FormItem>
                <FormLabel>BIC</FormLabel>
                <FormControl><Input {...field} /></FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
        </div>
      </section>

      <section className="space-y-3">
        <SectionTitle>Contrat</SectionTitle>
        <div className="grid gap-3 sm:grid-cols-2">
          <FormField
            control={control}
            name="hire_date"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Date d&apos;entrée</FormLabel>
                <FormControl><Input {...field} type="date" /></FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
          <FormField
            control={control}
            name="seniority_reference_date"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Date d&apos;ancienneté (facultatif)</FormLabel>
                <FormControl><Input {...field} value={field.value ?? ''} type="date" /></FormControl>
                <p className="text-xs text-muted-foreground">
                  Vide : la date d&apos;entrée. À remplir pour une reprise d&apos;ancienneté (mutation dans le
                  groupe, intérim avant l&apos;embauche). Sert à la prime d&apos;ancienneté et au maintien de salaire,
                  aux congés d&apos;ancienneté si la société l&apos;a choisi, et s&apos;imprime sur le bulletin.
                </p>
                <FormMessage />
              </FormItem>
            )}
          />
          <FormField
            control={control}
            name="job_title"
            render={({ field }) => (
              <FormItem className="sm:col-span-2">
                <FormLabel>Intitulé du poste</FormLabel>
                <FormControl><Input {...field} /></FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
        </div>
        <EmployeeContractConfigFormFields control={control} />
        {brutAvantRepriseUtile(contractType, dateEntree, dateFinContrat) && (
          <FormField
            control={control}
            name="specificites_paie.brut_contrat_avant_reprise"
            render={({ field }) => (
              <FormItem className="sm:max-w-sm">
                <FormLabel>Brut de ce contrat payé avant Martine (€)</FormLabel>
                <FormControl>
                  <Input {...field} value={field.value ?? ''} inputMode="decimal" placeholder="Rien à ajouter" />
                </FormControl>
                <p className="text-xs text-muted-foreground">
                  Bruts de l&apos;ancien logiciel, de l&apos;entrée au 31 décembre d&apos;avant la reprise, ajoutés
                  à la base de la prime de précarité. Contrat commencé l&apos;année de la reprise : laisser vide.
                </p>
                <FormMessage />
              </FormItem>
            )}
          />
        )}
        {isForfaitJour && (
          <FormField
            control={control}
            name="specificites_paie.forfait_annual_days"
            render={({ field }) => (
              <FormItem className="sm:max-w-sm">
                <FormLabel>Jours du forfait annuel (forfait réduit)</FormLabel>
                <FormControl>
                  <Input {...field} value={field.value ?? ''} inputMode="decimal" placeholder="Forfait de la société" />
                </FormControl>
                <p className="text-xs text-muted-foreground">
                  Seulement si le contrat prévoit moins de jours que la société (ex. 43 pour un jour par
                  semaine). Vide : le forfait de la société. Sert au calcul de la réduction générale.
                </p>
                <FormMessage />
              </FormItem>
            )}
          />
        )}
        <RetraiteProgressiveFields
          control={control}
          isForfaitJour={Boolean(isForfaitJour)}
          joursForfait={joursForfaitSaisis ?? ''}
        />
        <div className="grid gap-3 sm:grid-cols-2">
          <FormField
            control={control}
            name="code_pcs"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Code PCS-ESE</FormLabel>
                <FormControl>
                  <PcsEseField
                    value={field.value ?? ''}
                    onChange={field.onChange}
                    poste={poste ?? ''}
                    statut={statut ?? ''}
                    employeeId={employeeId}
                    apprenti={isApprentissageContract(contractType)}
                    diplomePrepare={diplomePrepare}
                    changement={changementPcs}
                  />
                </FormControl>
                <p className="text-xs text-muted-foreground">Déclaré en DSN (S21.G00.40.004). Choisi dans la liste officielle ; 9999 si la profession est inconnue.</p>
                <FormMessage />
              </FormItem>
            )}
          />
          {isCddContract(contractType) && (
            <CodeDsnSelectField
              control={control}
              name="specificites_paie.dsn_reprise.motif_recours"
              label="Motif de recours du CDD"
              codes={MOTIFS_RECOURS_CDD}
            />
          )}
          {isApprentissageContract(contractType) && (
            <CodeDsnSelectField
              control={control}
              name="specificites_paie.dsn_reprise.niveau_diplome_prepare"
              label="Niveau de diplôme préparé"
              codes={NIVEAUX_DIPLOME_PREPARE}
            />
          )}
          {isApprentissageContract(contractType) && (
            <FormField
              control={control}
              name="specificites_paie.dsn_reprise.date_fin_contrat"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Date de fin prévue du contrat</FormLabel>
                  <FormControl><Input {...field} type="date" /></FormControl>
                  <p className="text-xs text-muted-foreground">
                    Déclarée en DSN : la fin du contrat d'apprentissage écrite sur le contrat.
                  </p>
                  <FormMessage />
                </FormItem>
              )}
            />
          )}
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <FormField
            control={control}
            name="duree_hebdomadaire"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Durée hebdomadaire (h)</FormLabel>
                <FormControl>
                  <Input
                    {...field}
                    type="number"
                    min={0}
                    // Au centième : un temps partiel à 8,08 h ou 24,25 h était
                    // refusé par le navigateur, qui bloquait l'enregistrement.
                    step="0.01"
                    onChange={(e) => field.onChange(e.target.valueAsNumber || '')}
                  />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
          <FormField
            control={control}
            name="is_temps_partiel"
            render={({ field }) => (
              <FormItem className="flex items-center gap-2 space-y-0 sm:col-span-2">
                <FormControl>
                  <Checkbox checked={field.value} onCheckedChange={field.onChange} />
                </FormControl>
                <FormLabel className="font-normal">Temps partiel</FormLabel>
              </FormItem>
            )}
          />
          {tempsDeTravailModifie ? (
            <FormField
              control={control}
              name="temps_travail_a_partir_du"
              render={({ field }) => {
                const correction = Boolean(field.value) && field.value === valeursInitiales?.hire_date;
                return (
                  <FormItem className="sm:col-span-2">
                    <FormLabel>Nouveau temps de travail à partir du</FormLabel>
                    <FormControl>
                      <Input
                        type="date"
                        value={field.value ?? ''}
                        disabled={correction}
                        onChange={(e) => field.onChange(e.target.value)}
                        className="sm:max-w-xs"
                      />
                    </FormControl>
                    <label className="flex items-center gap-2 text-sm">
                      <Checkbox
                        checked={correction}
                        onCheckedChange={(c) =>
                          field.onChange(c === true ? valeursInitiales?.hire_date : '')
                        }
                      />
                      C&apos;est une correction : valable depuis l&apos;embauche
                    </label>
                    <p className="text-xs text-muted-foreground">
                      {correction
                        ? "L'ancienne valeur était une erreur : la DSN ne déclare aucun avenant."
                        : isForfaitJour
                          ? "Date de l'avenant : la DSN déclare le changement à cette date. Le forfait de la fiche vaut pour tous les mois : un bulletin d'avant cette date, recalculé, prendrait le nouveau. Vide : le 1er du mois en cours."
                          : "Date de l'avenant. Avant cette date, les bulletins gardent l'ancienne durée ; une semaine coupée compte chaque jour avec sa durée. La DSN déclare le changement à cette date. Vide : le 1er du mois en cours."}
                    </p>
                    {!isForfaitJour && !correction && field.value && !field.value.endsWith('-01') ? (
                      <p className="text-xs text-amber-700">
                        Pas un 1er du mois : le bulletin de ce mois-là se calcule en entier sur la
                        nouvelle durée (salaire, taux horaire) ; seules les semaines suivent la date.
                      </p>
                    ) : null}
                    <FormMessage />
                  </FormItem>
                );
              }}
            />
          ) : null}
        </div>
      </section>

      <section className="space-y-3">
        <SectionTitle>Rémunération</SectionTitle>
        <div className="grid gap-3 sm:grid-cols-2">
          {employeeId && companyId ? (
            <ChangerSalaire
              employeeId={employeeId}
              companyId={companyId}
              salaireActuel={
                Number(salaireVerrouille ? salaireBase : salaireInitial) || null
              }
              avecHistorique={salaireVerrouille}
              salairePlanifie={salairePlanifie}
            />
          ) : null}
          {salaireVerrouille && employeeId && companyId ? null : (
          <FormField
            control={control}
            name="salaire_de_base.valeur"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Salaire de base mensuel brut (€)</FormLabel>
                <FormControl>
                  <Input
                    {...field}
                    type="number"
                    min={0}
                    step="any"
                    onChange={(e) => field.onChange(e.target.valueAsNumber || '')}
                  />
                </FormControl>
                <FormMessage />
                {avertissementSalaireNonDate(salaireInitial, field.value) ? (
                  <p role="status" className="text-xs text-amber-700">
                    {avertissementSalaireNonDate(salaireInitial, field.value)}
                  </p>
                ) : null}
                <BrutPourDureeHint salaire={salaireBase} dureeHebdo={dureeHebdo} baseA35h={Boolean(salaireBaseA35h)} />
              </FormItem>
            )}
          />
          )}
          {Number(dureeHebdo) > 35 && (
            <FormField
              control={control}
              name="specificites_paie.salaire_hors_hs_structurelles"
              render={({ field }) => (
                <FormItem className="flex flex-row items-center justify-between gap-4 rounded-md border border-dashed p-4">
                  <div className="space-y-1">
                    <FormLabel>Salaire saisi pour 35 h</FormLabel>
                    <p className="text-xs text-muted-foreground">
                      Activé : les heures au-delà de 35 h sont payées en plus, {texteMajoration(majorationHs)}. Désactivé :
                      le montant saisi couvre toute la durée du contrat. Change le prochain bulletin calculé.
                    </p>
                  </div>
                  <FormControl>
                    <Switch checked={Boolean(field.value)} onCheckedChange={field.onChange} />
                  </FormControl>
                </FormItem>
              )}
            />
          )}
          <FormField
            control={control}
            name="collective_agreement_id"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Convention collective</FormLabel>
                <Select
                  onValueChange={(v) => field.onChange(v === '__none__' ? null : v)}
                  value={field.value ?? '__none__'}
                >
                  <FormControl>
                    <SelectTrigger><SelectValue placeholder="Aucune" /></SelectTrigger>
                  </FormControl>
                  <SelectContent>
                    <SelectItem value="__none__">Aucune</SelectItem>
                    {field.value && conventionHorsListe(companyAgreements, field.value) ? (
                      <SelectItem value={field.value}>{LIBELLE_CONVENTION_HORS_LISTE}</SelectItem>
                    ) : null}
                    {companyAgreements.map((a) => (
                      <SelectItem key={a.collective_agreement_id} value={a.collective_agreement_id}>
                        {getCollectiveAgreementLabel(a)}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                {avertissementConventionDeLaFiche(companyAgreements, field.value) ? (
                  <p className="text-xs text-amber-800" data-testid="avertissement-convention">
                    {avertissementConventionDeLaFiche(companyAgreements, field.value)}
                  </p>
                ) : null}
                <FormMessage />
              </FormItem>
            )}
          />
          {selectedCcId && classificationsCc.length > 0 && (
            <FormField
              control={control}
              name="classification_conventionnelle"
              render={({ field }) => (
                <FormItem className="sm:col-span-2">
                  <FormLabel>Classification conventionnelle</FormLabel>
                  <Select
                    onValueChange={(key) => {
                      const c = classificationsCc.find((item) => valeurDuChoix(item) === key);
                      if (c) field.onChange({
                        groupe_emploi: c.groupe_emploi,
                        classe_emploi: c.classe_emploi,
                        coefficient: c.coefficient,
                      });
                    }}
                    // '' : la liste reste contrôlée et montre « Choisir une classification »
                    // quand rien n'est choisi, au lieu d'un ancien choix.
                    value={valeurDuChoix(field.value) ?? ''}
                  >
                    <FormControl>
                      <SelectTrigger><SelectValue placeholder="Choisir une classification" /></SelectTrigger>
                    </FormControl>
                    <SelectContent>
                      {classificationsCc.filter((c) => valeurDuChoix(c)).map((c) => {
                        const key = valeurDuChoix(c) ?? '';
                        return (
                          <SelectItem key={key} value={key}>
                            {libelleClassification(c)}
                          </SelectItem>
                        );
                      })}
                    </SelectContent>
                  </Select>
                  <FormMessage />
                </FormItem>
              )}
            />
          )}
        </div>
      </section>

      {!payrollFocus && (
      <section className="space-y-3">
        <SectionTitle>Organisation</SectionTitle>
        <FormField
          control={control}
          name="team_id"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Équipe</FormLabel>
              <Select
                onValueChange={(v) => field.onChange(v === '__none__' ? '' : v)}
                value={field.value || '__none__'}
              >
                <FormControl>
                  <SelectTrigger><SelectValue placeholder="Aucune équipe" /></SelectTrigger>
                </FormControl>
                <SelectContent>
                  <SelectItem value="__none__">Aucune équipe</SelectItem>
                  {activeTeams.map((t) => (
                    <SelectItem key={t.id} value={t.id}>{t.name}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <FormMessage />
            </FormItem>
          )}
        />
      </section>
      )}

      <section className="space-y-3">
        <SectionTitle>Paie sociale</SectionTitle>
        <div className="space-y-4">
          <div>
            <p className="mb-1 text-sm font-medium">Mutuelle</p>
            <p className="mb-2 text-xs text-muted-foreground">
              Affectation paie : choisissez la formule correspondant au bulletin d&apos;adhésion
              {companyOrganismeLabel ? ` ${companyOrganismeLabel}` : ' de l\'organisme'} et au
              statut du salarié.
            </p>
            {loadingMutuelles ? (
              <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
            ) : availableMutuelles.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                Aucune formule configurée dans Mon Entreprise.
              </p>
            ) : filteredMutuelles.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                Aucune formule compatible avec le statut {statut ?? 'du salarié'}.
              </p>
            ) : (
              <FormField
                control={control}
                name="specificites_paie.mutuelle.mutuelle_type_ids"
                render={({ field }) => (
                  <FormItem>
                    <MutuelleSelectionField
                      mutuelles={availableMutuelles}
                      values={field.value ?? []}
                      onChangeValues={(ids) => field.onChange(ids)}
                      employeeStatut={statut}
                      companyOrganismeLabel={companyOrganismeLabel}
                      loading={loadingMutuelles}
                      emptyMessage={
                        filteredMutuelles.length === 0
                          ? `Aucune formule compatible avec le statut ${statut ?? 'du salarié'}.`
                          : 'Aucune formule configurée dans Mon Entreprise.'
                      }
                    />
                    <FormMessage />
                  </FormItem>
                )}
              />
            )}
            {mutuelleIdsChoisies.length === 0 ? <DispenseMutuelleFields control={control} /> : null}
          </div>

          <div>
            <p className="mb-2 text-sm font-medium">Prévoyance</p>
            <PrevoyanceAffiliationFields
              control={control}
              namePrefix="specificites_paie.prevoyance"
              fiche={{ ...fichePrevoyance, statut, contract_type: contractType }}
            />
          </div>

          <FormField
            control={control}
            name="specificites_paie.personnel_rd_eligible_jei"
            render={({ field }) => (
              <FormItem className="flex flex-row items-start space-x-3 space-y-0 rounded-md border p-4">
                <FormControl>
                  <Checkbox checked={field.value ?? false} onCheckedChange={field.onChange} />
                </FormControl>
                <div className="space-y-1 leading-none">
                  <FormLabel>Personnel R&amp;D éligible à l&apos;exonération JEI</FormLabel>
                  <p className="text-xs text-muted-foreground">
                    Chercheurs, ingénieurs, techniciens R&amp;D, gestionnaires de projet R&amp;D, etc.
                    {!companyJeiActive ? (
                      <>
                        {' '}
                        L&apos;entreprise doit avoir le statut JEI activé dans{' '}
                        <Link
                          to="/company?tab=paie&section=jei"
                          className="text-primary underline-offset-2 hover:underline"
                        >
                          Paramètres paie
                        </Link>
                        .
                      </>
                    ) : null}
                  </p>
                </div>
              </FormItem>
            )}
          />

          <div className="grid gap-3 sm:grid-cols-2">
            <FormField
              control={control}
              name="specificites_paie.titres_restaurant.nombre_par_mois"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Titres-restaurant / mois</FormLabel>
                  <FormControl>
                    <Input
                      {...field}
                      type="number"
                      min={0}
                      onChange={(e) => field.onChange(Number.parseInt(e.target.value, 10) || 0)}
                    />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />
            <FormField
              control={control}
              name="specificites_paie.titres_restaurant.valeur_faciale"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Valeur d’un titre (€)</FormLabel>
                  <FormControl>
                    <Input
                      {...field}
                      type="number"
                      min={0}
                      step="0.01"
                      onChange={(e) => field.onChange(e.target.valueAsNumber || 0)}
                    />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />
            <FormField
              control={control}
              name="specificites_paie.titres_restaurant.part_patronale"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Part patronale par titre (€)</FormLabel>
                  <FormControl>
                    <Input
                      {...field}
                      type="number"
                      min={0}
                      step="0.01"
                      onChange={(e) => field.onChange(e.target.valueAsNumber || 0)}
                    />
                  </FormControl>
                  <p className="text-xs text-muted-foreground">
                    Le bulletin retient du net la part salariale : (valeur − part patronale) × nombre.
                  </p>
                  <FormMessage />
                </FormItem>
              )}
            />
            <FormField
              control={control}
              name="specificites_paie.transport.abonnement_mensuel_total"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Abonnement transport (€/mois)</FormLabel>
                  <FormControl>
                    <Input
                      {...field}
                      type="number"
                      min={0}
                      step="0.01"
                      onChange={(e) => field.onChange(e.target.valueAsNumber || 0)}
                    />
                  </FormControl>
                  <p className="text-xs text-muted-foreground">
                    Remboursement URSSAF : 50 % du montant ajouté au net à payer.
                  </p>
                  <FormMessage />
                </FormItem>
              )}
            />
            <FormField
              control={control}
              name="specificites_paie.transport.indemnite_mensuelle_nette"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>{LIBELLE_INDEMNITE_TRAJET}</FormLabel>
                  <FormControl>
                    <Input
                      {...field}
                      type="number"
                      min={0}
                      step="0.01"
                      onChange={(e) => field.onChange(e.target.valueAsNumber || 0)}
                    />
                  </FormControl>
                  <p className="text-xs text-muted-foreground">{AIDE_INDEMNITE_TRAJET}</p>
                  <FormMessage />
                </FormItem>
              )}
            />
            <FormField
              control={control}
              name="specificites_paie.transport.indemnite_date_effet"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Date d'effet de l'avenant</FormLabel>
                  <FormControl>
                    <Input
                      type="date"
                      value={field.value ?? ""}
                      onChange={(e) => field.onChange(e.target.value || null)}
                    />
                  </FormControl>
                  <p className="text-xs text-muted-foreground">
                    L'indemnité n'est générée qu'à partir de ce mois. Laisser vide pour
                    l'appliquer sans limite de date.
                  </p>
                  <FormMessage />
                </FormItem>
              )}
            />
          </div>

          {showDeplacementAstreinte && (
            <div className="space-y-3 rounded-lg border border-dashed p-4 sm:col-span-2">
              <FormField
                control={control}
                name="specificites_paie.deplacement_astreinte.enabled"
                render={({ field }) => (
                  <FormItem className="flex items-center gap-2 space-y-0">
                    <FormControl>
                      <Checkbox checked={Boolean(field.value)} onCheckedChange={field.onChange} />
                    </FormControl>
                    <FormLabel className="font-normal">Déplacement astreinte (indemnité km)</FormLabel>
                  </FormItem>
                )}
              />
              {deplacementAstreinteEnabled && (
                <div className="grid gap-3 sm:grid-cols-3">
                  <FormField
                    control={control}
                    name="specificites_paie.deplacement_astreinte.distance_km_one_way"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>Distance aller simple (km)</FormLabel>
                        <FormControl>
                          <Input
                            {...field}
                            type="number"
                            min={0}
                            step="0.1"
                            value={field.value ?? ''}
                            onChange={(e) =>
                              field.onChange(
                                e.target.value === '' ? undefined : e.target.valueAsNumber,
                              )
                            }
                          />
                        </FormControl>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                  <FormField
                    control={control}
                    name="specificites_paie.deplacement_astreinte.vehicle_cv"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>Puissance fiscale (CV)</FormLabel>
                        <FormControl>
                          <Input
                            {...field}
                            type="number"
                            min={1}
                            step={1}
                            value={field.value ?? ''}
                            onChange={(e) =>
                              field.onChange(
                                e.target.value === '' ? undefined : e.target.valueAsNumber,
                              )
                            }
                          />
                        </FormControl>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                  <FormField
                    control={control}
                    name="specificites_paie.deplacement_astreinte.vehicle_type"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>Type de véhicule</FormLabel>
                        <Select value={field.value ?? 'voitures'} onValueChange={field.onChange}>
                          <FormControl>
                            <SelectTrigger>
                              <SelectValue />
                            </SelectTrigger>
                          </FormControl>
                          <SelectContent>
                            <SelectItem value="voitures">Voiture</SelectItem>
                            <SelectItem value="motocyclettes">Motocyclettes</SelectItem>
                            <SelectItem value="cyclomoteurs">Cyclomoteurs</SelectItem>
                          </SelectContent>
                        </Select>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                </div>
              )}
              <p className="text-xs text-muted-foreground">
                Utilisé pour l&apos;indemnité km en astreinte (franchise et barème configurés au niveau entreprise).
              </p>
            </div>
          )}

          <p className="text-xs text-muted-foreground">
            Le taux de prélèvement à la source ne se saisit pas ici : il vient des retours de la
            DGFiP et se suit sur la page « Taux de prélèvement à la source ».
          </p>
        </div>
      </section>

      {/* Montré aussi en mode paie, case décochée : la section n'apparaissait
          que si la case était déjà cochée, et personne ne pouvait la cocher
          ([D6-5], 12/10/2026). Les champs du titre suivent la case. */}
      <section className="space-y-3">
        <SectionTitle>Titre de séjour</SectionTitle>
        <FormField
          control={control}
          name="is_subject_to_residence_permit"
          render={({ field }) => (
            <FormItem className="flex items-center gap-2 space-y-0">
              <FormControl>
                <Checkbox checked={field.value} onCheckedChange={field.onChange} />
              </FormControl>
              <FormLabel className="font-normal">Soumis à titre de séjour</FormLabel>
            </FormItem>
          )}
        />
        {isResidencePermit && statutTitre ? (
          <p className="text-sm text-muted-foreground" data-testid="titre-sejour-statut">
            {statutTitre}
          </p>
        ) : null}
        {isResidencePermit && (
          <div className="grid gap-3 sm:grid-cols-2">
            <FormField
              control={control}
              name="residence_permit_type"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Type</FormLabel>
                  <FormControl><Input {...field} /></FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />
            <FormField
              control={control}
              name="residence_permit_number"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Numéro</FormLabel>
                  <FormControl><Input {...field} /></FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />
            <FormField
              control={control}
              name="residence_permit_expiry_date"
              render={({ field }) => (
                <FormItem className="sm:col-span-2">
                  <FormLabel>Date d&apos;expiration</FormLabel>
                  <FormControl><Input {...field} type="date" /></FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />
          </div>
        )}
      </section>
    </div>
  );
}
