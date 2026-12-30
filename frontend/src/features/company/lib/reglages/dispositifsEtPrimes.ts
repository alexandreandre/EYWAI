import type { CarteDeReglages } from "./types";

const AUCUN = "Aucun effet sur le bulletin.";
const ASSISTANT = "Assistant DOETH";

export const CARTES_DISPOSITIFS: CarteDeReglages[] = [
  {
    id: "jei",
    onglet: "paie",
    section: "exoneration",
    titre: "Statut JEI — Jeune Entreprise Innovante",
    fichiers: ["features/company/components/JeiSettingsCard.tsx"],
    role: "L'exonération de cotisations patronales des jeunes entreprises innovantes. Elle ne vaut que pour les salariés marqués « personnel R&D » sur leur fiche.",
    reglages: [
      { libelle: "Entreprise bénéficiant du statut JEI", fait: "Ouvre l'exonération.", effet: "Une ligne d'exonération baisse les cotisations patronales des salariés de recherche.", defaut: "Éteint.", quand: "Quand la société a la preuve de son statut. Déposez-la dans « Pièces de la société ».", motsCles: ["jeune entreprise innovante", "recherche", "r&d", "exonération"] },
      { libelle: "Date de création de l’établissement", fait: "Le point de départ de l'exonération.", effet: "L'exonération s'arrête le 31 décembre de la 7e année.", motsCles: ["7 ans", "création"] },
      { libelle: "Taux d’exonération", fait: "La part des cotisations exonérée. 1 vaut 100 %.", effet: "Change le montant de l'exonération. Elle reste limitée à 4,5 SMIC par salarié et à un plafond par établissement.", defaut: "1, soit 100 %.", quand: "Normalement jamais." },
    ],
  },
  {
    id: "cse",
    onglet: "paie",
    section: "dialogue-social",
    titre: "Statut CSE",
    fichiers: ["features/company/components/CseStatusCard.tsx"],
    role: "Dit où en est le CSE. La carte apparaît seulement si la société doit en avoir un.",
    reglages: [
      { libelle: "Statut", fait: "Élu, carence, élection en cours, etc.", effet: "Aucun effet sur le bulletin. Change le bandeau de conformité de la page.", quand: "Après une élection ou un procès-verbal de carence.", motsCles: ["élections", "comité social", "carence", "élus"] },
      { libelle: "Carence valide jusqu’au", fait: "La date de fin du procès-verbal de carence.", effet: "Aucun effet sur le bulletin. Après cette date, le bandeau signale une action à faire.", motsCles: ["pv de carence"] },
      { libelle: "Notes", fait: "Un commentaire pour vous.", effet: AUCUN },
    ],
  },
  {
    id: "medailles",
    onglet: "paie",
    section: "primes-distinctions",
    titre: "Médailles du travail",
    fichiers: ["features/company/components/WorkMedalSettingsCard.tsx"],
    role: "Les primes versées à un nombre d'années donné. Rien n'est payé sans votre accord sur chaque dossier.",
    reglages: [
      { libelle: "Activer les médailles du travail", fait: "Martine repère les salariés qui arrivent à un palier et ouvre un dossier.", effet: "Aucun effet tant que le dossier n'est pas validé.", defaut: "Éteint.", motsCles: ["médaille", "prime 20 ans", "gratification"] },
      { libelle: "Base d'ancienneté", fait: "La date d'où l'on compte : la date d'ancienneté, l'embauche, ou l'embauche plus la reprise en mois.", effet: "Change la date à laquelle un salarié atteint un palier.", defaut: "Embauche + reprise saisie en mois.", motsCles: ["reprise d'ancienneté"] },
      { libelle: "Rappel avant palier (mois)", fait: "Prévient avant la date du palier.", effet: AUCUN, defaut: "6 mois." },
      { libelle: "Barème des primes", fait: "Une ligne par palier : années, libellé du bulletin, montant fixe ou nombre de mois de salaire.", effet: "Fixe le montant proposé et le nom de la ligne au bulletin.", defaut: "20 ans 400 €, 30 ans 600 €, 35 ans 800 €, 40 ans 1 000 €.", quand: "Selon l'usage ou l'accord de la société.", motsCles: ["argent", "vermeil", "or", "montant", "palier"] },
      { libelle: "Ajouter un palier", fait: "Ajoute une ligne au barème, par exemple 10 ans.", effet: "Une prime à 10, 15 ou 25 ans n'est pas une médaille officielle : elle est soumise à cotisations. En 2026, une médaille officielle est exonérée jusqu'à un mois de salaire de base. À partir de 2027, elle est soumise.", motsCles: ["10 ans", "15 ans", "cotisations", "exonération"] },
      { libelle: "Lancer le scan", fait: "Cherche tout de suite les salariés concernés.", effet: "Crée des dossiers à valider. Rien n'est payé.", quand: "Après avoir changé le barème." },
    ],
  },
  {
    id: "dossiers-medailles",
    onglet: "paie",
    section: "primes-distinctions",
    titre: "Dossiers médailles",
    fichiers: ["features/work-medals/components/WorkMedalCasesList.tsx"],
    role: "Les primes de médaille qui attendent votre décision, une ligne par salarié.",
    reglages: [
      { libelle: "Mois de paie", fait: "Le mois où payer la prime. L'année se choisit à côté.", effet: "La prime arrive dans les saisies de ce mois.", motsCles: ["année"] },
      { libelle: "Montant (optionnel)", fait: "Remplace le montant du barème pour ce salarié.", effet: "Change la prime versée.", defaut: "Vide : le montant du barème." },
      { libelle: "Valider et créer la saisie paie", fait: "Accepte le dossier.", effet: "Ajoute la prime aux saisies du mois choisi. Elle sera sur le bulletin au prochain calcul.", quand: "Avant de calculer les bulletins du mois." },
      { libelle: "Ignorer", fait: "Ferme le dossier sans payer.", effet: AUCUN },
    ],
  },
  {
    id: "oeth",
    onglet: "paie",
    section: "oeth",
    titre: "OETH — Obligation d'emploi TH",
    fichiers: ["features/company/components/OethSettingsCard.tsx"],
    role: "L'obligation d'employer 6 % de travailleurs handicapés à partir de 20 salariés, et l'aide au calcul de la contribution annuelle. Martine n'écrit pas encore cette contribution dans la DSN d'avril : elle la signale, vous la complétez.",
    reglages: [
      { libelle: "Forcer assujettissement OETH", fait: "Dit que la société est concernée, même si Martine compte moins de 20 salariés.", effet: "Aucun effet sur le bulletin. Change le suivi du taux et le calcul annuel.", defaut: "Éteint : Martine regarde l'effectif.", motsCles: ["travailleur handicapé", "agefiph", "20 salariés", "handicap", "rqth"] },
      { libelle: "Date franchissement 20 salariés", fait: "Le jour où la société a atteint 20 salariés.", effet: "Aucun effet sur le bulletin. Pendant 5 ans, la contribution n'est pas due.", quand: "Quand la société passe 20 salariés.", motsCles: ["seuil", "neutralisation", "5 ans"] },
      { libelle: "Code accord agréé (AAETH)", fait: "Le code de l'accord sur l'emploi des travailleurs handicapés, si la société en a un.", effet: "Aucun effet sur le bulletin. Sert au calcul annuel.", motsCles: ["accord agréé"] },
      { libelle: "SIRET établissement déclarant DSN", fait: "L'établissement qui déclare pour toute l'entreprise.", effet: "Aucun effet : aucun calcul de Martine ne lit cette case aujourd'hui.", motsCles: ["siret"] },
      { libelle: "Enregistrer les externes", groupe: ASSISTANT, fait: "Garde les intérimaires et les autres salariés handicapés qui ne sont pas à votre effectif. Chaque ligne a un type, un effectif moyen (EMA) et un montant.", effet: "Aucun effet sur le bulletin. Baisse la contribution annuelle.", quand: "Au début de l'année, pour l'année d'avant.", motsCles: ["intérimaires", "stagiaires", "boeth"] },
      { libelle: "Enregistrer les déductions", groupe: ASSISTANT, fait: "Garde les dépenses qui se déduisent, par exemple une sous-traitance à une entreprise adaptée.", effet: "Aucun effet sur le bulletin. Baisse la contribution annuelle.", motsCles: ["esat", "entreprise adaptée", "dépenses"] },
      { libelle: "Enregistrer les postes ECAP", groupe: ASSISTANT, fait: "Garde les métiers qui demandent des aptitudes particulières.", effet: "Aucun effet sur le bulletin. Baisse la contribution annuelle.", motsCles: ["ecap", "pcs-ese", "maçon", "chauffeur"] },
      { libelle: "Appliquer les EMA URSSAF", groupe: ASSISTANT, fait: "Prend les effectifs que l'Urssaf vous a envoyés, à la place de ceux de Martine.", effet: "Aucun effet sur le bulletin. Change la contribution annuelle.", quand: "Quand le courrier de l'Urssaf arrive.", motsCles: ["effectif moyen annuel", "urssaf"] },
      { libelle: "Recalculer la DOETH", groupe: ASSISTANT, fait: "Refait le calcul de l'année.", effet: "Aucun effet sur le bulletin.", quand: "Après chaque changement dans l'assistant.", motsCles: ["doeth", "contribution", "déclaration annuelle"] },
    ],
  },
];
