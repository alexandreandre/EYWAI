import type { CarteDeReglages } from "./types";

const AUCUN = "Aucun effet sur le bulletin.";
const FORMULE = "Fenêtre « Nouvelle formule de mutuelle »";
const PREVOYANCE = "Fenêtre « Nouvelle formule de prévoyance »";

export const CARTES_MUTUELLE: CarteDeReglages[] = [
  {
    id: "mutuelle",
    onglet: "mutuelle",
    titre: "Mutuelle & complémentaire santé",
    fichiers: ["features/company/components/CompanyMutuelleSection.tsx"],
    role: "L'organisme et les formules de mutuelle de la société. La même carte existe dans « Paramètres paie ».",
    reglages: [
      { libelle: "Nom de l'organisme", fait: "Le nom de la mutuelle de la société.", effet: "Affiché aux salariés quand la formule n'a pas son propre organisme. Aucun effet sur les montants.", motsCles: ["assureur", "complémentaire santé"] },
      { libelle: "Choix de la formule par le salarié", fait: "Laisse chaque salarié choisir sa formule depuis son espace.", effet: "Son choix change la cotisation de ses prochains bulletins.", defaut: "Éteint : la RH choisit.", motsCles: ["espace salarié", "libre-service"] },
      { libelle: "Libellé *", groupe: FORMULE, fait: "Le nom de la formule, par exemple « Isolé ».", effet: "Reconnaît la formule sur la fiche du salarié.", quand: "À la création du contrat de mutuelle.", motsCles: ["isolé", "famille", "nom de la formule"] },
      { libelle: "Organisme (optionnel)", groupe: FORMULE, fait: "Un organisme différent pour cette formule.", effet: "Remplace le nom de l'organisme de la société pour les salariés." },
      { libelle: "Pack de couverture", groupe: FORMULE, fait: "Isolé, duo ou famille.", effet: "Range les formules dans la liste montrée aux salariés. Aucun effet sur les montants.", motsCles: ["isolé", "duo", "famille"] },
      { libelle: "Catégorie salariale", groupe: FORMULE, fait: "Qui peut choisir cette formule : tous, cadres ou non-cadres.", effet: "Les autres salariés ne la voient pas dans leur choix.", motsCles: ["cadre", "non-cadre"] },
      { libelle: "Montant salarial (€) *", groupe: FORMULE, fait: "La part payée par le salarié chaque mois.", effet: "Retirée du net.", quand: "Chaque mois de janvier, quand l'organisme change ses prix.", motsCles: ["part salariale", "cotisation mutuelle", "tarif"] },
      { libelle: "Montant patronal (€) *", groupe: FORMULE, fait: "La part payée par la société chaque mois.", effet: "Ajoutée aux charges patronales et au net imposable.", quand: "Chaque mois de janvier.", motsCles: ["part patronale", "50 %", "tarif"] },
      { libelle: "Part patronale soumise à CSG (défiscalisation)", groupe: FORMULE, fait: "Ajoute la part patronale à la base de la CSG.", effet: "Change la CSG et la CRDS du salarié.", quand: "Gardez la case cochée pour une mutuelle obligatoire.", motsCles: ["csg", "crds", "réintégration"] },
      { libelle: "Salariés souscrivant à cette formule", groupe: FORMULE, fait: "Donne la formule à plusieurs salariés d'un coup.", effet: "Leur cotisation de mutuelle change au prochain calcul.", motsCles: ["affecter", "attribuer"] },
      { libelle: "Désactiver", fait: "Arrête une formule. « Activer » la remet.", effet: "Tant qu'un salarié a cette formule sur sa fiche, son bulletin ne se calcule plus.", quand: "Après avoir donné une autre formule à tous ses salariés.", motsCles: ["supprimer", "arrêter", "formule"] },
    ],
  },
  {
    id: "prevoyance",
    onglet: "mutuelle",
    titre: "Prévoyance",
    fichiers: [
      "features/company/components/MutuelleManagementTab.tsx",
      "features/company/components/CompanyPrevoyanceFormulesSection.tsx",
    ],
    role: "Les formules de prévoyance. Martine donne à chaque salarié celle de sa catégorie, à sa création, à l'import d'une DSN et quand son statut change.",
    reglages: [
      { libelle: "Nouvelle formule", fait: "Ouvre la fenêtre pour créer une formule.", effet: "Rien ne change avant l'enregistrement.", quand: "À la signature d'un contrat de prévoyance.", motsCles: ["prévoyance", "contrat", "cadre"] },
      { libelle: "Nom de la formule", groupe: PREVOYANCE, fait: "Le nom que vous verrez sur les fiches.", effet: AUCUN },
      { libelle: "Pour qui", groupe: PREVOYANCE, fait: "Cadres, non-cadres ou tous.", effet: "Martine donne la formule aux salariés de cette catégorie.", motsCles: ["cadre", "non-cadre", "catégorie"] },
      { libelle: "Attribuée d'office aux salariés de cette catégorie", groupe: PREVOYANCE, fait: "Choisit la formule à donner quand il y en a plusieurs pour la même catégorie.", effet: "Une formule seule est toujours donnée. Une prévoyance déjà choisie sur une fiche n'est jamais remplacée.", motsCles: ["par défaut", "automatique"] },
      { libelle: "Libellé de la ligne", groupe: PREVOYANCE, fait: "Le nom de la cotisation.", effet: "Imprimé sur le bulletin.", motsCles: ["décès", "incapacité"] },
      { libelle: "Taux salarial (%)", groupe: PREVOYANCE, fait: "La part du salarié.", effet: "Retirée du net.", quand: "Quand l'assureur change ses taux.", motsCles: ["taux", "part salariale"] },
      { libelle: "Taux patronal (%)", groupe: PREVOYANCE, fait: "La part de la société.", effet: "Ajoutée aux charges patronales et à la base de la CSG.", quand: "Quand l'assureur change ses taux.", motsCles: ["1,50 %", "part patronale"] },
      { libelle: "Base", groupe: PREVOYANCE, fait: "La part du salaire sur laquelle le taux s'applique.", effet: "Change le montant de la cotisation.", motsCles: ["tranche a", "tranche b", "plafond"] },
      { libelle: "Mettre à jour ces fiches", fait: "Recopie la formule modifiée sur les fiches qui portent encore les anciens taux.", effet: "Les prochains bulletins prennent les nouveaux taux. Sans ce clic, les fiches gardent les anciens.", quand: "Juste après avoir changé un taux.", motsCles: ["appliquer", "nouveau taux"] },
    ],
  },
];

export const CARTES_DOCUMENTS: CarteDeReglages[] = [
  {
    id: "bibliotheque",
    onglet: "modeles",
    titre: "Bibliothèque de documents",
    fichiers: ["features/company/components/DocumentLibraryTab.tsx", "pages/rh/CompanyPage.tsx"],
    role: "Vos modèles de contrats, d'avenants et d'attestations. Sans modèle à vous, Martine prend le sien. Aucune case de cet onglet ne change un montant.",
    reglages: [
      { libelle: "Ajouter un modèle", fait: "Envoie votre fichier Word (.docx) ou HTML, 5 Mo au plus.", effet: "Martine remplit ce modèle à la place du sien.", quand: "Quand vous voulez votre propre contrat ou attestation.", motsCles: ["contrat", "avenant", "attestation", "word", "modèle"] },
      { libelle: "Type de document", groupe: "Fenêtre « Ajouter un modèle »", fait: "Dit à quoi sert le modèle : CDI, CDD, avenant, attestation, etc.", effet: "Le modèle sert pour ce type de document seulement.", motsCles: ["cdi", "cdd"] },
      { libelle: "Nom du modèle (optionnel)", groupe: "Fenêtre « Ajouter un modèle »", fait: "Un nom pour le retrouver.", effet: AUCUN },
      { libelle: "Définir comme modèle par défaut", fait: "Choisit le modèle utilisé quand il y en a plusieurs du même type.", effet: "Les prochains documents de ce type partent de ce modèle.", motsCles: ["défaut", "principal"] },
      { libelle: "Variables disponibles", fait: "La liste des mots que Martine remplace : nom, salaire, date d'entrée, etc.", effet: "Un mot mal écrit dans votre fichier ne se remplit pas. Martine dit combien elle n'en reconnaît pas.", quand: "Avant de préparer votre fichier Word.", motsCles: ["champs", "publipostage", "accolades"] },
      { libelle: "Importer ma fiche de poste", fait: "Envoie votre modèle de fiche de poste.", effet: "Martine n'a pas de fiche de poste à elle : sans votre modèle, elle n'en prépare pas.", quand: "« Modèle exemple » donne un point de départ.", motsCles: ["fiche de poste", "poste"] },
      { libelle: "Remplacer (nouvelle version)", groupe: "Menu d'un modèle", fait: "Envoie un fichier plus récent.", effet: "Les prochains documents prennent la nouvelle version. L'ancienne reste dans l'historique.", motsCles: ["mettre à jour", "version"] },
      { libelle: "Renommer", groupe: "Menu d'un modèle", fait: "Change le nom du modèle dans la liste.", effet: AUCUN },
      { libelle: "Historique des versions", groupe: "Menu d'un modèle", fait: "Montre les anciens fichiers et permet d'en remettre un.", effet: "Une version restaurée sert aux prochains documents.", motsCles: ["restaurer", "ancienne version"] },
      { libelle: "Archiver", groupe: "Menu d'un modèle", fait: "Retire le modèle de la liste. Réservé au RH principal.", effet: "Les documents déjà faits restent.", motsCles: ["supprimer", "retirer"] },
    ],
  },
];

export const CARTES_UTILISATEURS: CarteDeReglages[] = [
  {
    id: "acces",
    onglet: "utilisateurs",
    titre: "Accès applicatifs",
    fichiers: ["pages/rh/UserManagement.tsx"],
    role: "Qui peut ouvrir Martine pour cette société, et avec quels droits. Cet onglet n'apparaît pas en mode paie.",
    reglages: [
      { libelle: "Ajouter un accès applicatif", fait: "Donne un accès à une personne : RH, manager, consultation, etc.", effet: AUCUN, quand: "À l'arrivée d'une personne qui doit travailler dans Martine.", motsCles: ["utilisateur", "compte", "mot de passe", "droits", "rôle", "inviter"] },
      { libelle: "Créer un collaborateur (fiche salarié)", groupe: "Autre création", fait: "Ouvre la liste des collaborateurs pour créer une fiche de salarié.", effet: "Un salarié a besoin d'une fiche pour être payé. Un accès seul ne suffit pas.", motsCles: ["embauche", "nouveau salarié", "fiche"] },
    ],
  },
];
