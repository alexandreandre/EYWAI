import type { CarteDeReglages } from "./types";

const EN_TETE = "Imprimée en tête des bulletins et des documents.";
const SUR_LES_DOCUMENTS = "Imprimé sur les contrats, les attestations et les documents que Martine prépare. Aucun effet sur les montants.";
const SUIVI_MEDICAL = "Montré aux salariés sur leur page de suivi médical. Aucun effet sur le bulletin.";

export const CARTES_FICHE: CarteDeReglages[] = [
  {
    id: "identite",
    onglet: "fiche",
    titre: "Identité de l'entreprise",
    fichiers: ["features/company/components/CompanyIdentityTab.tsx"],
    role: "Le nom, l'adresse et les numéros de la société. Le bouton « Modifier » ouvre les cases.",
    reglages: [
      { libelle: "Nom affiché", groupe: "Modifier l'identité", fait: "Le nom de la société dans Martine.", effet: "Imprimé sur le bulletin seulement si la raison sociale est vide.", quand: "À la création de la société.", motsCles: ["nom de la société", "renommer"] },
      { libelle: "Raison sociale", groupe: "Modifier l'identité", fait: "Le nom officiel de la société, celui du Kbis.", effet: EN_TETE, quand: "Quand le Kbis change.", motsCles: ["dénomination", "kbis"] },
      { libelle: "SIREN", groupe: "Modifier l'identité", fait: "Les 9 chiffres de la société.", effet: "La DSN prend le SIREN dans les 9 premiers chiffres du SIRET.", quand: "À la création de la société." },
      { libelle: "SIRET", groupe: "Modifier l'identité", fait: "Les 14 chiffres de l'établissement.", effet: "Imprimé sur le bulletin et déclaré dans la DSN. Sans lui, Martine ne peut pas faire la DSN.", quand: "À la création, ou quand l'établissement déménage.", motsCles: ["numéro d'établissement", "nic"] },
      { libelle: "Forme juridique", groupe: "Modifier l'identité", fait: "SAS, SARL, etc.", effet: "Aucun effet sur les montants.", motsCles: ["sas", "sarl", "statut juridique"] },
      { libelle: "Rue", groupe: "Modifier l'identité", fait: "L'adresse de la société.", effet: "Imprimée en tête des bulletins et déclarée dans la DSN.", quand: "Quand la société déménage.", motsCles: ["adresse", "siège"] },
      { libelle: "Code postal", groupe: "Modifier l'identité", fait: "Le code postal de la société.", effet: "Imprimé en tête des bulletins et déclaré dans la DSN.", quand: "Quand la société déménage.", motsCles: ["adresse"] },
      { libelle: "Ville", groupe: "Modifier l'identité", fait: "La ville de la société.", effet: "Imprimée en tête des bulletins et déclarée dans la DSN.", quand: "Quand la société déménage.", motsCles: ["adresse", "commune"] },
      { libelle: "Téléphone", groupe: "Modifier l'identité", fait: "Le téléphone de la société.", effet: "Imprimé dans l'en-tête des documents. Aucun effet sur les montants." },
      { libelle: "Email", groupe: "Modifier l'identité", fait: "L'adresse électronique de la société.", effet: "Aucun effet sur les montants.", motsCles: ["mail", "courriel"] },
      { libelle: "Site web", groupe: "Modifier l'identité", fait: "Le site de la société.", effet: "Aucun effet sur les montants." },
      { libelle: "Nom du signataire", groupe: "Signataire des documents RH", fait: "La personne qui signe les documents.", effet: SUR_LES_DOCUMENTS, quand: "Quand le signataire change.", motsCles: ["signature", "gérant", "président", "directeur"] },
      { libelle: "Qualité", groupe: "Signataire des documents RH", fait: "La fonction du signataire, par exemple « Présidente ».", effet: SUR_LES_DOCUMENTS, quand: "Quand le signataire change.", motsCles: ["fonction", "titre du signataire"] },
      { libelle: "Nom du service", groupe: "Service de santé au travail", fait: "Le nom, l'adresse, le téléphone et l'adresse électronique de la médecine du travail, dans les cases qui suivent.", effet: SUIVI_MEDICAL, quand: "À la création, ou quand la société change de service.", motsCles: ["médecine du travail", "visite médicale", "médecin"] },
    ],
  },
  {
    id: "pieces",
    onglet: "fiche",
    titre: "Pièces de la société",
    fichiers: ["features/company/components/CompanyPiecesCard.tsx"],
    role: "Les documents qui prouvent les réglages : Kbis et statuts, contrat de mutuelle, contrat de prévoyance, adhésion à la fédération, justificatif JEI, accord sur le temps de travail.",
    reglages: [
      { libelle: "Déposer", fait: "Range un fichier PDF ou une photo (JPG, PNG) en face de la pièce attendue.", effet: "Aucun effet sur le bulletin ni la DSN : la pièce sert de preuve.", quand: "Dès que vous avez le document. La carte dit combien de pièces manquent.", motsCles: ["kbis", "statuts", "contrat mutuelle", "contrat prévoyance", "justificatif", "document", "joindre"] },
    ],
  },
];

export const CARTES_CONVENTION: CarteDeReglages[] = [
  {
    id: "conventions",
    onglet: "paie",
    section: "convention-collective",
    titre: "Conventions collectives",
    fichiers: ["components/CollectiveAgreementCard.tsx"],
    role: "La convention de la société. Martine en tire les minimas, la prime d'ancienneté et les règles d'heures sup.",
    reglages: [
      { libelle: "Ajouter", fait: "Attribue une convention à la société.", effet: "Les règles de la convention s'appliquent aux prochains calculs.", quand: "À la création de la société, ou si l'activité change.", motsCles: ["ccn", "idcc", "convention", "métallurgie", "plasturgie", "syntec", "branche"] },
    ],
  },
  {
    id: "prime-anciennete",
    onglet: "paie",
    section: "convention-collective",
    titre: "Prime d'ancienneté",
    fichiers: ["features/company/components/PrimeAncienneteSettingsCard.tsx"],
    role: "Pour s'écarter de la règle de la convention. Une case vide garde la règle de la convention.",
    reglages: [
      { libelle: "Valeur du point (override €)", fait: "Remplace la valeur du point que Martine connaît pour votre département.", effet: "Change la prime d'ancienneté de tous les salariés dont la prime se calcule au point.", defaut: "Vide : la valeur de la convention.", quand: "Quand la société applique une valeur plus haute que la convention.", motsCles: ["ancienneté", "point", "valeur du point", "métallurgie"] },
      { libelle: "Ancienneté minimum (override)", fait: "Remplace l'ancienneté à partir de laquelle la prime est due.", effet: "Sous ce seuil, pas de prime d'ancienneté au bulletin.", defaut: "Vide : le seuil de la convention.", motsCles: ["années", "3 ans", "seuil d'ancienneté"] },
      { libelle: "Mode prorata (override)", fait: "Choisit comment la prime se réduit pour un mois incomplet ou un temps partiel : heures du contrat, jours du forfait, ou jamais.", effet: "Change le montant de la prime d'ancienneté des mois incomplets et des temps partiels.", defaut: "Utiliser la règle CCN.", motsCles: ["temps partiel", "absence", "prorata"] },
    ],
  },
];
