import { MESSAGE_FORFAIT_REDUIT, joursDuForfaitSaisis } from './forfaitReduit';
import {
  MESSAGE_BRUT_AVANT_REPRISE,
  brutAvantRepriseSaisi,
  brutAvantRepriseUtile,
} from './brutAvantReprise';
import { RETRAITE_PROGRESSIVE_VIDE, erreursRetraiteProgressive } from './retraiteProgressive';
import { z } from 'zod';
import { classificationSaisieSchema } from '@/features/employees/utils/classificationConventionnelle';
import { titresRestaurantSchema } from '@/lib/titresRestaurant';
import { needsContractEndDate } from '@/constants/contracts';
import { FORMAT_PCS_ESE } from '@/constants/dsnFiche';
import { ibanBienForme, ibanProblem } from '@/lib/iban';
import { bicFieldSchema } from '@/lib/ibanSchema';
import { isEmployeeCadre } from '@/lib/mutuelleUtils';
import {
  DISPENSE_VIDE,
  problemesDispense,
} from '@/features/employee-detail/components/dispenseMutuelle';
import { prevoyanceFicheSchema } from '@/features/employees/utils/prevoyanceSchema';
import { MESSAGE_SALAIRE_TROP_ELEVE, SALAIRE_MENSUEL_MAXIMUM } from '@/lib/salaireVraisemblable';

export const employeeProfileEditSchema = z
  .object({
    first_name: z.string().min(2, { message: 'Prénom requis.' }),
    last_name: z.string().min(2, { message: 'Nom requis.' }),
    // Nom d'usage (marital…) : imprimé sur le bulletin à la place du nom de
    // naissance ; vide, c'est le nom de naissance.
    nom_usage: z.string().optional().default(''),
    // Facultatif : un salarié créé sans e-mail (ou repris de la DSN sans e-mail)
    // doit pouvoir voir sa fiche complétée ; un e-mail saisi doit être juste.
    email: z
      .string()
      .trim()
      .refine((v) => !v || z.string().email().safeParse(v).success, { message: 'Adresse e-mail invalide.' }),
    phone_number: z.string().optional(),
    salary_payment_method: z.enum(['virement', 'cheque', 'especes']).optional(),
    // Jamais bloquant : la clé absente est calculée, une clé fausse est signalée (lib/nir.ts).
    nir: z.string(),
    date_naissance: z.string().refine((d) => d && !Number.isNaN(Date.parse(d)), {
      message: 'Date de naissance requise.',
    }),
    lieu_naissance: z.string().optional().default(''),
    nationalite: z.string().optional().default(''),
    adresse: z.object({
      rue: z.string().min(2, { message: 'Rue requise.' }),
      code_postal: z.string().min(5, { message: 'Code postal requis.' }),
      ville: z.string().min(2, { message: 'Ville requise.' }),
    }),
    coordonnees_bancaires: z.object({
      // Facultatif pour un salarié payé par chèque ou en espèces (voir plus bas).
      iban: z.string(),
      bic: bicFieldSchema,
    }),
    hire_date: z.string().refine((d) => d && !Number.isNaN(Date.parse(d)), {
      message: "Date d'entrée requise.",
    }),
    // Date d'ancienneté : vide, la date d'entrée. Reprise d'ancienneté
    // (mutation dans le groupe, intérim avant l'embauche) : prime et congés
    // d'ancienneté, maintien de salaire, bulletin.
    seniority_reference_date: z.string().optional().default(''),
    job_title: z.string().min(2, { message: 'Intitulé du poste requis.' }),
    contract_type: z.string().min(2, { message: 'Type de contrat requis.' }),
    statut: z.string().min(2, { message: 'Statut requis.' }),
    is_forfait_jour: z.boolean(),
    is_temps_partiel: z.boolean(),
    duree_hebdomadaire: z.coerce.number().positive({ message: 'Durée hebdomadaire requise.' }),
    // Horaire daté : la nouvelle durée vaut à partir de cette date (vide : le 1er du mois).
    temps_travail_a_partir_du: z.string().optional().default(''),
    contract_end_date: z.string().optional(),
    date_debut_execution: z.string().optional(),
    date_conclusion_contrat: z.string().optional(),
    salaire_de_base: z.object({
      valeur: z.coerce
        .number()
        .positive({ message: 'Le salaire doit être positif.' })
        .max(SALAIRE_MENSUEL_MAXIMUM, { message: MESSAGE_SALAIRE_TROP_ELEVE }),
    }),
    collective_agreement_id: z.string().nullable().optional(),
    // Une fiche sans classification part d'une liste vide (03/11/2026) : rien
    // d'office, et l'enregistrement des autres champs n'est pas bloqué.
    classification_conventionnelle: classificationSaisieSchema,
    // Déclaré en DSN (S21.G00.40.004), rangé dans la classification.
    code_pcs: z
      .string()
      .trim()
      .refine((v) => !v || FORMAT_PCS_ESE.test(v), {
        message: 'Code PCS-ESE : trois chiffres et une lettre minuscule (ex. 674a), ou 9999 si la profession est inconnue.',
      }),
    team_id: z.string().optional(),
    specificites_paie: z.object({
      transport: z.object({
        abonnement_mensuel_total: z.coerce.number().min(0),
        indemnite_mensuelle_nette: z.coerce.number().min(0).optional().default(0),
        indemnite_date_effet: z.string().nullable().optional(),
      }),
      titres_restaurant: titresRestaurantSchema,
      mutuelle: z.object({
        mutuelle_type_ids: z.array(z.string()).optional(),
        // Dispense posée par la RH (D911-2, R242-1-6) : voir dispenseMutuelle.ts.
        dispense: z
          .object({
            active: z.boolean().default(false),
            motif: z.string().default(''),
            demande_recue_le: z.string().default(''),
            justificatif_recu_le: z.string().default(''),
            fin_le: z.string().default(''),
          })
          .default({ ...DISPENSE_VIDE }),
      }),
      prevoyance: prevoyanceFicheSchema,
      // Déclarés en DSN seulement : motif de recours d'un CDD (S21.G00.40.021),
      // niveau de diplôme préparé et date de fin prévue d'un apprenti
      // (S21.G00.30.025, S21.G00.40.010).
      dsn_reprise: z.object({
        motif_recours: z.string(),
        niveau_diplome_prepare: z.string(),
        date_fin_contrat: z.string().default(''),
      }),
      maintien_regime_apprenti: z.boolean().optional(),
      personnel_rd_eligible_jei: z.boolean().optional(),
      // Au-delà de 35 h : salaire saisi en base 35 h (moteur : salaire_hors_hs_structurelles).
      salaire_hors_hs_structurelles: z.boolean().optional(),
      // Forfait jours réduit (jours par an) ; vide : le forfait de la société.
      forfait_annual_days: z.string().optional().default(''),
      // CDD commencé avant la reprise : brut des années d'avant (prime de précarité).
      brut_contrat_avant_reprise: z.string().optional().default(''),
      // Retraite progressive et cotisations vieillesse sur un temps plein.
      retraite_progressive: z
        .object({
          actif: z.boolean(),
          quotite: z.string(),
          date_debut: z.string(),
          date_fin: z.string(),
          vieillesse_temps_plein: z.boolean(),
          complementaire_temps_plein: z.boolean(),
          prise_en_charge_part_salariale: z.boolean(),
          salaire_temps_plein: z.string(),
        })
        .default({ ...RETRAITE_PROGRESSIVE_VIDE }),
      deplacement_astreinte: z
        .object({
          enabled: z.boolean().optional().default(false),
          distance_km_one_way: z.coerce.number().min(0).optional(),
          vehicle_cv: z.coerce.number().min(1).optional(),
          vehicle_type: z
            .enum(['voitures', 'motocyclettes', 'cyclomoteurs'])
            .optional()
            .default('voitures'),
        })
        .optional(),
    }),
    is_subject_to_residence_permit: z.boolean(),
    residence_permit_expiry_date: z.string().optional(),
    residence_permit_type: z.string().optional(),
    residence_permit_number: z.string().optional(),
  })
  .superRefine((data, ctx) => {
    // Pas de RIB à exiger hors virement ; un IBAN saisi doit être bien formé. Sa clé
    // ou sa longueur fausse ne bloquent pas la fiche : le formulaire l'avertit et
    // le virement le bloque (avertissementIban).
    const sansVirement =
      data.salary_payment_method === 'cheque' || data.salary_payment_method === 'especes';
    const iban = data.coordonnees_bancaires.iban;
    if (!(sansVirement && !iban.trim()) && !ibanBienForme(iban)) {
      const probleme = ibanProblem(iban);
      if (probleme) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          message: probleme,
          path: ['coordonnees_bancaires', 'iban'],
        });
      }
    }
    if (needsContractEndDate(data.contract_type) && !data.contract_end_date?.trim()) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: 'Date de fin de contrat requise pour un CDD ou un stage.',
        path: ['contract_end_date'],
      });
    }
    if (isEmployeeCadre(data.statut) && !data.specificites_paie.prevoyance.adhesion) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: 'Adhésion prévoyance requise pour un cadre.',
        path: ['specificites_paie', 'prevoyance', 'adhesion'],
      });
    }
    // La dispense ne se montre que sans formule : cachée, elle ne bloque rien.
    const mutuelle = data.specificites_paie.mutuelle;
    if ((mutuelle.mutuelle_type_ids ?? []).length === 0) {
      for (const { champ, message } of problemesDispense(mutuelle.dispense)) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          message,
          path: ['specificites_paie', 'mutuelle', 'dispense', champ],
        });
      }
    }
    if (data.specificites_paie.prevoyance.adhesion) {
      const lignes = data.specificites_paie.prevoyance.lignes_specifiques ?? [];
      lignes.forEach((ligne, index) => {
        if (!ligne.libelle?.trim()) {
          ctx.addIssue({
            code: z.ZodIssueCode.custom,
            message: 'Le libellé est requis.',
            path: ['specificites_paie', 'prevoyance', 'lignes_specifiques', index, 'libelle'],
          });
        }
      });
    }
    if (
      data.is_forfait_jour &&
      Number.isNaN(joursDuForfaitSaisis(data.specificites_paie.forfait_annual_days))
    ) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: MESSAGE_FORFAIT_REDUIT,
        path: ['specificites_paie', 'forfait_annual_days'],
      });
    }
    if (
      brutAvantRepriseUtile(data.contract_type, data.hire_date, data.contract_end_date) &&
      Number.isNaN(brutAvantRepriseSaisi(data.specificites_paie.brut_contrat_avant_reprise))
    ) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: MESSAGE_BRUT_AVANT_REPRISE,
        path: ['specificites_paie', 'brut_contrat_avant_reprise'],
      });
    }
    const erreursRp = erreursRetraiteProgressive(data.specificites_paie.retraite_progressive);
    for (const [champ, message] of Object.entries(erreursRp)) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message,
        path: ['specificites_paie', 'retraite_progressive', champ],
      });
    }
    const anciennete = data.seniority_reference_date?.trim();
    if (anciennete && data.hire_date && anciennete > data.hire_date) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: "La date d'ancienneté ne peut pas être après la date d'entrée.",
        path: ['seniority_reference_date'],
      });
    }
    // Titre de séjour sans date : la fiche s'enregistre, le titre se dit
    // « À compléter » partout (alerte plutôt que refus, 12/10/2026).
  });

export type EmployeeProfileEditFormValues = z.infer<typeof employeeProfileEditSchema>;
