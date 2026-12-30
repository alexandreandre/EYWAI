import type { CarteDeReglages } from "./types";

const CARTE_PARAMETRES = "features/company/components/CompanyPayrollParamsEditCard.tsx";
const RECALCUL = "Les brouillons passent « À recalculer ». Un bulletin validé ne change pas.";

export const CARTES_TAUX: CarteDeReglages[] = [
  {
    id: "taux-affiches",
    onglet: "paie",
    section: "taux-paie",
    titre: "Taux spécifiques",
    fichiers: ["features/company/components/CompanyPayrollTab.tsx"],
    role: "Rappel des taux de la société. Rien ne se modifie dans ce tableau.",
    lectureSeule: true,
    reglages: [
      { libelle: "Taux Accident Travail (AT/MP)", fait: "Montre le taux d'accident du travail en vigueur. Il se change dans la carte du dessous.", effet: "Cotisation patronale d'accident du travail.", motsCles: ["accident du travail", "atmp"] },
      { libelle: "Taux Versement Mobilité (VM)", fait: "Montre le taux du versement mobilité.", effet: "Cotisation patronale « versement mobilité », à partir de 11 salariés.", motsCles: ["transport", "versement transport"] },
      { libelle: "Taux FNAL", fait: "Montre le taux du FNAL (aide au logement).", effet: "Cotisation patronale FNAL. Son taux dépend du seuil de 50 salariés.", motsCles: ["logement"] },
    ],
  },
  {
    id: "periode-affichee",
    onglet: "paie",
    section: "taux-paie",
    titre: "Paramètres de période de paie",
    fichiers: ["features/company/components/CompanyPayrollTab.tsx"],
    role: "Rappel de la période de paie. Rien ne se modifie dans ce tableau.",
    lectureSeule: true,
    reglages: [
      { libelle: "Arrêté des variables", fait: "Montre la règle choisie : avant-dernier vendredi, mois civil ou autre jour. Elle se change dans la carte du dessous.", effet: "Dit quelles heures et quelles primes entrent dans la paie du mois.", motsCles: ["période de paie", "clôture"] },
      { libelle: "Jour de fin de période", fait: "Montre le jour de la semaine où la période s'arrête.", effet: "Rappel, sans autre effet.", motsCles: ["vendredi"] },
      { libelle: "Occurrence de la paie", fait: "Montre lequel de ces jours est retenu dans le mois.", effet: "Rappel, sans autre effet.", motsCles: ["avant-dernier"] },
    ],
  },
  {
    id: "parametres-paie",
    onglet: "paie",
    section: "taux-paie",
    titre: "Compléter les paramètres paie",
    fichiers: [CARTE_PARAMETRES, "features/company/lib/parametresPaie.ts", "features/company/lib/periodePaie.ts"],
    role: "Les réglages de paie qui valent pour toute la société.",
    reglages: [
      { libelle: "Taux AT/MP (%)", fait: "Le taux d'accident du travail notifié par la Carsat.", effet: `Change la cotisation patronale d'accident du travail. ${RECALCUL}`, quand: "Chaque début d'année, quand la notification arrive.", motsCles: ["accident du travail", "carsat", "atmp", "notification"] },
      { libelle: "Arrêté de la période de paie", fait: "Dit jusqu'à quel jour les heures, les absences et les primes comptent : l'avant-dernier vendredi, le mois civil, ou un jour au choix.", effet: `Décide quelles semaines d'heures sup, de paniers et de primes entrent dans la paie du mois. ${RECALCUL}`, quand: "À la création de la société. Évitez de le changer en cours d'année.", motsCles: ["période de paie", "clôture", "date d'arrêté", "variables", "vendredi", "mois civil"] },
      { libelle: "Taux d'assurance chômage notifié par l'URSSAF (%)", fait: "Le taux du bonus-malus, si la société en reçoit un.", effet: `Change la cotisation patronale de chômage, sauf pour les apprentis. ${RECALCUL}`, defaut: "Vide : le taux normal.", quand: "Quand la notification arrive. Le taux va de 2,95 % à 5 %.", motsCles: ["bonus-malus", "chômage", "france travail"] },
      { libelle: "Effectif retenu pour les seuils en", fait: "L'effectif moyen de l'année précédente, que l'Urssaf communique chaque année.", effet: `Décide des seuils : 11 (formation, versement mobilité), 20 (heures sup, repos compensateur) et 50 salariés (FNAL, réduction générale). ${RECALCUL}`, defaut: "Sans saisie, Martine compte les comptes de la société et le signale sur le bulletin.", quand: "Chaque mois de janvier.", motsCles: ["nombre de salariés", "seuil", "50 salariés", "11 salariés", "20 salariés"] },
      { libelle: "Date de paiement des salaires", fait: "Le dernier jour du mois, ou le jour de l'arrêté des variables.", effet: `Change la date de paiement imprimée sur le bulletin. ${RECALCUL}`, defaut: "Jour de l'arrêté des variables.", motsCles: ["virement", "date de virement", "payé le"] },
      { libelle: "Valorisation des congés payés", fait: "Choisit comment un jour de congé est payé. « Maintien » : le salaire continue. « Dixième, quand il est plus favorable » : chaque mois, Martine compare le maintien et le dixième, et verse le plus élevé. « Maintien, avec régularisation au dixième une fois par an » : le salaire continue, et la différence se verse une fois par an.", effet: `Change l'indemnité de congés payés. ${RECALCUL} La loi donne au salarié le plus avantageux des deux. Avec les deux « Maintien », si le dixième donnait plus, Martine dit de combien au dernier mois de la période de congés et à la sortie. Vous le versez par une ligne « Régularisation de congés payés ». Avec la régularisation annuelle, elle le redit chaque mois tant que ce n'est pas versé. Si elle n'a pas pu comparer, elle le dit aussi.`, defaut: "Dixième, quand il est plus favorable.", quand: "À la création de la société, puis ne plus y toucher.", motsCles: ["congés payés", "cp", "dixième", "1/10", "maintien de salaire", "régularisation"] },
      { libelle: "Retenue d'une absence (maladie, sans solde, absence injustifiée)", fait: "« Lissée » : une heure d'absence vaut le salaire divisé par 151,67 h, et une journée de forfait le salaire divisé par 21,67 jours. « Réelle » : on divise par les heures ou les jours du mois.", effet: `Change le montant retenu pour une absence. ${RECALCUL}`, defaut: "Lissée.", quand: "À la création de la société.", motsCles: ["maladie", "sans solde", "absence injustifiée", "taux horaire", "retenue"] },
      { libelle: "Bulletins visibles par les salariés", fait: "Dès la validation, ou à un jour fixe du mois suivant, du 1er au 28.", effet: "Aucun effet sur les montants. Un bulletin visible ne se modifie plus sans le débloquer. Un bulletin de départ est visible dès sa validation.", defaut: "Le 1er du mois suivant.", quand: "Selon le jour où vous voulez que les salariés le voient.", motsCles: ["espace salarié", "mise à disposition", "publier", "consulter", "remise du bulletin"] },
      { libelle: "Journée de solidarité (date de l'année en cours)", fait: "Le jour férié travaillé au titre de la solidarité.", effet: `Ce jour est compris dans le salaire du mois : Martine ne retient rien. ${RECALCUL}`, defaut: "Vide : le lundi de Pentecôte.", quand: "Chaque année, si la société choisit un autre jour.", motsCles: ["pentecôte", "7 heures", "solidarité"] },
      { libelle: "IBAN du compte", groupe: "Compte bancaire de la société", fait: "Le compte qui paie les salaires.", effet: "Aucun bulletin ne change. Sans lui, Martine ne prépare pas le fichier de virement.", quand: "Avant le premier virement, ou quand la banque change.", motsCles: ["rib", "banque", "virement", "sepa"] },
      { libelle: "BIC (facultatif)", groupe: "Compte bancaire de la société", fait: "Le code de la banque.", effet: "Écrit dans le fichier de virement.", motsCles: ["rib", "banque", "swift"] },
      { libelle: "Titulaire du compte", groupe: "Compte bancaire de la société", fait: "Le nom du compte qui paie.", effet: "Écrit dans le fichier de virement comme donneur d'ordre.", defaut: "Vide : le nom de la société.", motsCles: ["rib", "banque"] },
    ],
  },
];

export const CARTES_DECLARATIONS: CarteDeReglages[] = [
  {
    id: "synchronisation-dsn",
    onglet: "paie",
    section: "declarations",
    titre: "Synchronisation DSN",
    fichiers: ["features/dsn-import/components/DsnSyncModeCard.tsx"],
    role: "Dit d'où vient la paie de la société, et montre les mois de DSN déjà importés.",
    reglages: [
      { libelle: "Source de paie", fait: "« Paie hors Martine » : un autre logiciel fait la paie. « Paie calculée dans Martine ». « Reprise en cours » : on passe de l'un à l'autre. Le choix s'enregistre tout de suite.", effet: "Aucun effet sur les bulletins. Hors Martine ou en reprise, les indicateurs prennent les montants des DSN importées, et Martine signale les mois de DSN qui manquent.", defaut: "Paie calculée dans Martine.", quand: "Quand la société arrive dans Martine, puis quand la reprise est finie.", motsCles: ["cegid", "quadra", "reprise", "ancien logiciel", "import dsn"] },
    ],
  },
  {
    id: "reglages-dsn",
    onglet: "paie",
    section: "declarations",
    titre: "Réglages DSN",
    fichiers: [
      "features/company/components/DsnParametrageCard.tsx",
      "features/company/components/ContactsDeclaration.tsx",
      "features/company/components/ContratsComplementairesSection.tsx",
      "features/company/utils/dsnParametrage.ts",
      "features/company/utils/contactsDeclaration.ts",
    ],
    role: "Ce que Martine écrit en tête du fichier DSN : qui l'envoie, qui contacter, quelle Urssaf encaisse, quels contrats de mutuelle et de prévoyance.",
    reglages: [
      { libelle: "Reprendre une DSN déposée", fait: "Lit une DSN de l'ancien logiciel et remplit toute la carte.", effet: "Remplace l'émetteur, les contacts et les versements. Les contrats complémentaires restent si le fichier n'en porte pas.", quand: "À l'arrivée de la société : c'est le plus simple. Puis corrigez si besoin.", motsCles: ["import", "ancienne dsn", "quadra", "cegid"] },
      { libelle: "SIREN de l’émetteur", groupe: "Émetteur", fait: "Le SIREN de la société qui envoie la DSN. Son NIC, sa raison sociale et son adresse suivent dans les cases voisines.", effet: "Écrit en tête du fichier DSN.", quand: "À l'arrivée de la société, ou si l'émetteur change.", motsCles: ["déclarant", "émetteur", "nic", "adresse"] },
      { libelle: "SIRET de l’Urssaf", groupe: "Urssaf qui encaisse", fait: "Le SIRET de votre Urssaf, 14 chiffres. Ce n'est pas votre numéro de compte cotisant.", effet: "Écrit dans la DSN comme organisme qui reçoit les cotisations.", quand: "À l'arrivée de la société. Il se lit dans une DSN déjà déposée.", motsCles: ["urssaf", "compte cotisant", "numéro urssaf"] },
      { libelle: "IBAN du compte prélevé", groupe: "Urssaf qui encaisse", fait: "Le compte que l'Urssaf prélève.", effet: "Écrit dans la DSN pour le paiement des cotisations.", quand: "Quand la banque de la société change.", motsCles: ["prélèvement", "rib", "banque", "urssaf"] },
      { libelle: "BIC", groupe: "Urssaf qui encaisse", fait: "Le code de la banque du compte prélevé.", effet: "Écrit dans la DSN avec l'IBAN.", motsCles: ["banque", "swift"] },
      { libelle: "Nom du contact", groupe: "Contact de l’émetteur", fait: "La personne qui envoie la DSN. Son adresse électronique et son téléphone suivent.", effet: "Écrit en tête du fichier DSN.", quand: "Quand la personne change.", motsCles: ["déclarant", "interlocuteur"] },
      { libelle: "Contacts de la déclaration", fait: "Une ligne par personne à joindre au sujet de la DSN : nom, adresse électronique, téléphone.", effet: "La DSN porte un contact par destinataire coché. Aucun effet sur les cotisations.", quand: "Quand la personne qui suit la paie change.", motsCles: ["déclarant", "contact dsn", "interlocuteur", "gestionnaire"] },
      { libelle: "Destinataires", groupe: "Contacts de la déclaration", fait: "Les organismes pour lesquels cette personne est le contact : CPAM, France Travail, Urssaf, retraite, etc.", effet: "Sans contact pour les indemnités journalières (01), Martine ne peut pas faire un signalement d'arrêt.", quand: "Quand la même personne suit tout, cochez toutes les lignes utiles.", motsCles: ["cpam", "france travail", "urssaf", "retraite", "type de contact"] },
      { libelle: "Code NAF déclaré", fait: "Le code d'activité de la société.", effet: "Écrit dans la DSN. Vide, Martine prend celui de la fiche de la société.", motsCles: ["ape", "activité"] },
      { libelle: "IDCC", fait: "Le numéro de la convention collective, 4 chiffres.", effet: "Écrit dans la DSN. Vide, Martine prend celui de la fiche de la société pour les contrats.", motsCles: ["convention collective", "ccn"] },
      { libelle: "Lire une fiche de paramétrage", groupe: "Contrats complémentaires (prévoyance, santé)", fait: "Lit la fiche de l'organisme, même scannée, et propose les contrats.", effet: "Rien n'est écrit avant « Enregistrer les contrats ».", quand: "Quand l'organisme envoie une nouvelle fiche. Relisez la proposition.", motsCles: ["mutuelle", "prévoyance", "ctip"] },
      { libelle: "Référence", groupe: "Contrats complémentaires (prévoyance, santé)", fait: "Le numéro du contrat de mutuelle ou de prévoyance, donné par l'organisme.", effet: "Écrit dans la DSN : l'organisme retrouve ainsi vos cotisations.", quand: "À la signature d'un contrat. « Lire une fiche de paramétrage » remplit la ligne depuis le PDF de l'organisme.", motsCles: ["mutuelle", "prévoyance", "contrat", "fiche de paramétrage", "ctip", "adhésion"] },
      { libelle: "Organisme", groupe: "Contrats complémentaires (prévoyance, santé)", fait: "Le code de l'organisme qui assure.", effet: "Écrit dans la DSN avec le contrat.", motsCles: ["mutuelle", "assureur", "institution de prévoyance"] },
      { libelle: "Délégataire", groupe: "Contrats complémentaires (prévoyance, santé)", fait: "Le code du gestionnaire, si l'organisme en a un.", effet: "Écrit dans la DSN avec le contrat.", motsCles: ["courtier", "gestionnaire"] },
      { libelle: "Ordre", groupe: "Contrats complémentaires (prévoyance, santé)", fait: "Le numéro qui relie le contrat aux salariés dans la DSN.", effet: "Ne le changez plus après une DSN déposée : l'organisme ne ferait plus le lien.", motsCles: ["identifiant technique", "contrat"] },
    ],
  },
  {
    id: "depot-dsn",
    onglet: "paie",
    section: "declarations",
    titre: "Dépôt de la DSN — Net-entreprises",
    fichiers: ["features/net-entreprises/components/NetEntreprisesConfigCard.tsx"],
    role: "Rappel de qui dépose la DSN et avec quel compte. Martine prépare le fichier ; le déclarant le dépose lui-même sur net-entreprises.fr.",
    reglages: [
      { libelle: "Mode de dépôt", fait: "« Dépôt manuel » est le seul choix possible. L'envoi direct par Martine n'est pas encore disponible.", effet: "Rien ne part tout seul.", defaut: "Dépôt manuel.", motsCles: ["envoyer la dsn", "télétransmission", "api"] },
      { libelle: "Configuration active", fait: "Marque la configuration comme prête.", effet: "Rien ne part tout seul, même allumée.", defaut: "Éteinte." },
      { libelle: "SIRET déclarant", fait: "Le SIRET du compte net-entreprises qui dépose.", effet: "Aucun effet sur le bulletin ni sur le fichier DSN.", quand: "Quand le déclarant change.", motsCles: ["net-entreprises", "compte déclarant"] },
      { libelle: "Raison sociale du déclarant", fait: "Le nom de la société qui dépose.", effet: "Aucun effet sur le bulletin ni sur le fichier DSN." },
      { libelle: "Email de contact", fait: "L'adresse de la personne qui dépose.", effet: "Aucun effet sur le bulletin ni sur le fichier DSN." },
      { libelle: "Identifiant Net-entreprises", fait: "Un rappel du compte utilisé. Martine ne demande jamais le mot de passe.", effet: "Aucun effet sur le bulletin ni sur le fichier DSN.", motsCles: ["login", "compte"] },
    ],
  },
];
