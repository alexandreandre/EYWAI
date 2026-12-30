import type { CarteDeReglages } from "./types";

const AUCUN = "Aucun effet sur le bulletin.";
const PLANNING = { onglet: "paie", section: "planning" } as const;
const MODELE = "Fenêtre « Nouveau modèle de semaine »";
const POSTE = "Types de poste";
const REGLE = "Formulaire d'une règle";
const OPTIONS = "Options avancées d'une règle";
const ASTREINTE = "Formulaire d'une règle d'astreinte";

export const CARTES_PLANNING: CarteDeReglages[] = [
  {
    ...PLANNING,
    id: "modeles-semaine",
    titre: "Modèles de semaine",
    fichiers: ["features/company/components/WeekTemplatesSettingsCard.tsx", "features/company/components/DayBreaksEditor.tsx"],
    role: "Des semaines toutes prêtes, à poser ensuite dans les calendriers.",
    reglages: [
      { libelle: "Nouveau modèle", fait: "Ouvre la fenêtre pour créer une semaine.", effet: "Rien ne change tant que le modèle n'est pas posé dans un calendrier.", quand: "Quand un horaire revient souvent.", motsCles: ["semaine type", "horaire", "calendrier"] },
      { libelle: "Nom", groupe: MODELE, fait: "Le nom du modèle, pour le retrouver.", effet: AUCUN },
      { libelle: "Type de semaine", groupe: MODELE, fait: "Haute, basse ou neutre.", effet: "Aucun effet direct : sert à la modulation.", motsCles: ["semaine haute", "semaine basse"] },
      { libelle: "Heures", groupe: MODELE, fait: "Pour chaque jour coché : les heures, le début, la fin et la pause. Un jour vide compte 0 heure.", effet: "Ces heures deviennent les heures prévues du calendrier.", motsCles: ["début", "fin", "pause", "lundi", "vendredi"] },
      { libelle: "Payée", groupe: MODELE, fait: "La pause du jour est payée.", effet: "Une pause payée reste dans les heures. Une pause non payée en sort.", motsCles: ["pause payée", "pause"] },
      { libelle: "Commentaire RH", groupe: MODELE, fait: "Une note pour vous.", effet: AUCUN },
    ],
  },
  {
    ...PLANNING,
    id: "calendriers",
    titre: "Calendriers horaires",
    fichiers: ["features/admin-import/components/CompanySetupCalendarsPanel.tsx"],
    role: "Remplit les calendriers de tous les salariés à partir de modèles et de plans.",
    reglages: [
      { libelle: "Preset société", fait: "Un ensemble de modèles et de plans déjà préparé.", effet: "Aucun effet tant que vous n'avez pas cliqué « Appliquer le preset », puis généré.", quand: "À la création de la société.", motsCles: ["modèle", "horaires", "3x8"] },
      { libelle: "Nouveau plan", fait: "Relie un modèle, ou une alternance de semaines, à des salariés et à une période.", effet: "Sans date de fin, le calendrier se prolonge tout seul.", motsCles: ["alternance", "équipe", "roulement"] },
      { libelle: "Ce mois et les suivants", fait: "La période à remplir : ce mois et les suivants, ou toute la période des plans.", effet: "« Toute la période » réécrit aussi les mois passés.", defaut: "Ce mois et les suivants.", quand: "Gardez le choix de départ, sauf besoin précis." },
      { libelle: "Aperçu société", fait: "Montre combien de salariés sont concernés.", effet: "Rien n'est écrit." },
      { libelle: "Générer toute la société", fait: "Écrit les heures prévues dans les calendriers.", effet: "Les heures prévues servent aux absences, aux heures sup et aux paniers.", quand: "Après avoir regardé l'aperçu.", motsCles: ["planning", "remplir le calendrier"] },
    ],
  },
  {
    ...PLANNING,
    id: "planning-equipes",
    titre: "Planning équipes",
    fichiers: ["features/company/components/PlanningSettingsCard.tsx"],
    role: "Les postes de travail (matin, après-midi, nuit) et ce qu'ils déclenchent en paie.",
    reglages: [
      { libelle: "Postes partagés d’une convention (facultatif)", fait: "Ajoute les postes déjà prêts d'une convention.", effet: "Les postes apparaissent dans la liste. En modifier un en crée une copie pour votre société.", motsCles: ["convention", "poste"] },
      { libelle: "Vue équipe par défaut", fait: "Prévue pour ouvrir le planning sur la vue équipe.", effet: "Aucun effet : aucun écran ne lit cette case aujourd'hui.", defaut: "Éteinte." },
      { libelle: "Métriques paie (nuit / pause)", fait: "Compte les heures de nuit et les pauses payées quand un planning est enregistré.", effet: "Ces heures servent aux primes de nuit et aux pauses du bulletin.", defaut: "Allumé.", motsCles: ["nuit", "pause payée"] },
      { libelle: "Auto-générer variables avant bulletin", fait: "Prépare les primes de « Variables de paie » à chaque calcul de bulletin.", effet: "Les primes arrivent sur le bulletin sans clic. C'est le même réglage que dans « Variables de paie récurrentes ».", defaut: "Éteint.", motsCles: ["primes automatiques", "paniers"] },
      { libelle: "Pauses payées incluses dans le salaire de base", fait: "Dit que le salaire comprend déjà les pauses payées.", effet: "Allumé : pas de ligne « Pause rémunérée » sur le bulletin. Éteint : la pause s'ajoute au brut.", defaut: "Éteint.", quand: "Quand le salaire mensuel couvre déjà la pause.", motsCles: ["pause", "20 minutes"] },
      { libelle: "Code", groupe: POSTE, fait: "Le nom court du poste, et son libellé à côté.", effet: "Les règles de primes utilisent ce poste.", motsCles: ["libellé", "matin", "après-midi"] },
      { libelle: "Début", groupe: POSTE, fait: "L'heure de début du poste. « Fin » est l'heure de fin.", effet: "Sert à compter les heures de nuit.", motsCles: ["horaire", "fin"] },
      { libelle: "Pause payée (minutes)", groupe: POSTE, fait: "Le temps de pause payé dans ce poste.", effet: "Donne la ligne « Pause rémunérée », sauf si le salaire la comprend déjà.", defaut: "0.", motsCles: ["pause", "20 minutes"] },
      { libelle: "Poste de nuit (fin < début)", groupe: POSTE, fait: "Le poste finit le lendemain matin.", effet: "Sans cette case, un poste de 22 h à 6 h ne peut pas se lire.", motsCles: ["nuit", "22 h"] },
      { libelle: "Éligible panier repas", groupe: POSTE, fait: "Ce poste donne droit à un panier.", effet: "Le poste compte dans les paniers du mois.", defaut: "Coché.", motsCles: ["panier", "repas", "casse-croûte"] },
      { libelle: "Plages nuit standard (22h–6h, 5h–6h)", groupe: POSTE, fait: "Remplit les heures qui comptent comme heures de nuit.", effet: "Les heures du poste dans ces plages sont majorées.", motsCles: ["majoration de nuit", "nuit"] },
      { libelle: "Modèle 3×8 standard", groupe: POSTE, fait: "Crée d'un coup trois postes : matin, après-midi, nuit.", effet: "Les postes s'ajoutent à la liste.", quand: "Pour une société qui commence le travail en équipe.", motsCles: ["3x8", "équipes"] },
      { libelle: "Modèle 3×8 industriel (4h–20h)", groupe: POSTE, fait: "Crée d'un coup trois postes : matin 4 h-12 h, après-midi 12 h-20 h, nuit 20 h-4 h. Un poste déjà là reste.", effet: "Chaque poste a 20 minutes de pause payée, 30 minutes non payées et un panier. Le poste de nuit est majoré de 25 %.", quand: "Pour une société en équipes à ces horaires. Corrigez ensuite chaque poste.", motsCles: ["3x8", "équipes"] },
    ],
  },
];

const VARIABLES = { onglet: "paie", section: "variables-paie" } as const;
const CARTE_REGLES = "features/company/components/PayrollVariableRulesCard.tsx";

export const CARTES_VARIABLES: CarteDeReglages[] = [
  {
    ...VARIABLES,
    id: "jours-speciaux",
    titre: "Jours spéciaux paie (ponts / Noël)",
    fichiers: ["features/company/components/PayrollSpecialDaysCard.tsx"],
    role: "Les ponts et la semaine de Noël, pour les primes d'astreinte. À ne pas confondre avec les jours fériés.",
    reglages: [
      { libelle: "Date", fait: "Le jour du pont, ou un jour de la semaine de Noël.", effet: "Change la prime d'astreinte de la semaine.", quand: "Chaque année, avant les ponts.", motsCles: ["pont", "noël", "astreinte"] },
      { libelle: "Type", fait: "Pont, ou semaine de Noël.", effet: "Une règle d'astreinte lit ce jour pour verser la prime de pont.", motsCles: ["pont", "noël"] },
      { libelle: "Libellé (optionnel)", fait: "Un nom pour vous y retrouver.", effet: AUCUN },
    ],
  },
  {
    ...VARIABLES,
    id: "variables-paie",
    titre: "Variables de paie récurrentes",
    fichiers: [
      CARTE_REGLES,
      "features/company/components/ConditionsPointage.tsx",
      "features/company/lib/primesPointage.ts",
    ],
    role: "Les primes que Martine calcule seule chaque mois : paniers, assiduité, nuit, astreinte, trajet. Une règle par prime.",
    reglages: [
      { libelle: "Martine prépare ces primes à chaque calcul de bulletin", fait: "Allumé : les règles jouent à chaque calcul. Éteint : vous cliquez « Générer les saisies ».", effet: "Les primes arrivent sur le bulletin sans clic.", defaut: "Éteint.", motsCles: ["automatique", "primes", "paniers"] },
      { libelle: "Nouvelle prime liée aux pointages", fait: "Des modèles prêts : panier selon l'heure d'arrivée, pause payée, assiduité, heures de nuit.", effet: "Remplit le formulaire en bas de la carte. Rien ne change avant « Ajouter la règle ».", quand: "C'est le plus simple pour créer une prime.", motsCles: ["panier", "assiduité", "nuit", "pause", "modèle"] },
      { libelle: "Appliquer le modèle astreinte équipes", fait: "Crée d'un coup les règles d'astreinte : la semaine, le samedi, le dimanche, les kilomètres. Les règles déjà là restent.", effet: "Les quatre règles sont en « Suggestion » : elles se voient dans la simulation, sans rien écrire au bulletin tant que vous ne les passez pas en « Automatique ».", quand: "Pour commencer des astreintes. Vérifiez ensuite les montants.", motsCles: ["astreinte", "modèle", "équipe"] },
      { libelle: "Modèle équipes (paniers + prime nuit)", fait: "Crée d'un coup trois règles : panier de jour, panier de nuit, prime de nuit. Les règles déjà là restent.", effet: "Elles sont en « Automatique », mais sans montant : mettez le montant de chacune.", quand: "Pour une société en équipes, quand les types de poste sont créés.", motsCles: ["panier", "nuit", "3x8", "modèle"] },
      { libelle: "Libellé", groupe: REGLE, fait: "Le nom de la prime.", effet: "Imprimé sur le bulletin." },
      { libelle: "Type de règle", groupe: REGLE, fait: "Ce que Martine compte : un montant fixe par mois, les jours travaillés, les postes, les heures de nuit, les semaines d'astreinte, une semaine ou un mois sans absence, l'indemnité de trajet de la fiche.", effet: "Change la quantité payée.", motsCles: ["panier", "assiduité", "nuit", "astreinte", "trajet", "transport", "prime"] },
      { libelle: "Montant unitaire (€)", groupe: REGLE, fait: "Le montant d'un jour, d'un poste ou d'un mois, selon le type de règle. Le nom de la case change avec le type.", effet: "Multiplié par ce que Martine compte. Pour l'indemnité de trajet, le montant vient de la fiche du salarié.", motsCles: ["prix", "montant par jour", "montant hebdomadaire", "montant du panier"] },
      { libelle: "Types de poste concernés", groupe: REGLE, fait: "Les postes du planning qui donnent la prime.", effet: "Les autres postes ne comptent pas.", motsCles: ["équipe", "poste"] },
      { libelle: "Seulement les jours d'au moins (heures, facultatif)", groupe: REGLE, fait: "Le nombre d'heures à faire dans la journée pour avoir la prime.", effet: "Une journée plus courte ne compte pas.", defaut: "Vide : tous les jours travaillés.", motsCles: ["panier", "6 heures", "minimum"] },
      { libelle: "Seulement les postes qui commencent vers (facultatif)", groupe: REGLE, fait: "Les heures d'arrivée qui donnent la prime.", effet: "Une arrivée à une autre heure ne compte pas.", motsCles: ["heure d'arrivée", "équipe du matin", "panier"] },
      { libelle: "Un retard fait perdre la prime", groupe: REGLE, fait: "Lit les retards du calendrier.", effet: "Un jour de retard fait perdre la prime de ce jour, ou celle de la période pour l'assiduité.", motsCles: ["retard", "assiduité"] },
      { libelle: "Signaler les heures manquantes (prime à vérifier)", groupe: REGLE, fait: "Marque la prime « à vérifier » quand une journée a fait plus de 4 minutes de moins que prévu.", effet: "La prime reste versée : c'est à vous de la retirer.", motsCles: ["assiduité", "absence", "départ plus tôt"] },
      { libelle: "Ou payer des heures par jour au taux horaire (facultatif)", groupe: REGLE, fait: "Paie un nombre d'heures par jour travaillé, au taux du salarié, à la place d'un montant en euros.", effet: "Le montant change avec le salaire de chacun.", motsCles: ["pause payée", "habillage", "taux horaire"] },
      { libelle: "Exclure", groupe: REGLE, fait: "Retire les salariés au forfait jours, les cadres ou les alternants.", effet: "Ils ne reçoivent pas la prime.", motsCles: ["cadres", "alternants", "apprentis", "forfait jours"] },
      { libelle: "Salariés concernés", groupe: REGLE, fait: "Tous les salariés, ou ceux que vous cochez.", effet: "Seuls ces salariés reçoivent la prime.", defaut: "Tous.", motsCles: ["un seul salarié", "liste"] },
      { libelle: "Versée", groupe: REGLE, fait: "Pour l'assiduité : par semaine ou par mois sans absence.", effet: "Une semaine se paie dans le mois de son dimanche. Un arrêt ou une absence non payée font perdre la prime ; congés, RTT, fériés et congé maternité ne font rien perdre.", motsCles: ["assiduité", "présence"] },
      { libelle: "À temps partiel, au prorata de la durée du contrat (mi-temps : la moitié)", groupe: REGLE, fait: "Réduit la prime d'assiduité des temps partiels.", effet: "Un mi-temps reçoit la moitié.", motsCles: ["temps partiel", "mi-temps"] },
      { libelle: "Lire les heures de nuit sur les pointages (sans planning d'équipe)", groupe: REGLE, fait: "Compte les heures pointées dans la plage de nuit, de 22 h à 6 h ou selon vos heures.", effet: "Donne le nombre d'heures de nuit, sans planning d'équipe.", motsCles: ["nuit", "22 h", "5 h", "badge"] },
      { libelle: "Majoration en % du taux horaire", groupe: REGLE, fait: "Le supplément d'une heure de nuit.", effet: "Heures de nuit × taux horaire × ce pourcentage.", motsCles: ["nuit", "15 %", "25 %"] },
      { libelle: "Où le salarié prend son repas", groupe: REGLE, fait: "Sur le lieu de travail, en déplacement, ou au restaurant.", effet: "Fixe la limite exonérée par panier. Ce qui dépasse est soumis à cotisations, sur une ligne « Réintégration panier ».", defaut: "Sur le lieu de travail.", motsCles: ["panier", "urssaf", "7,50", "exonération", "repas"] },
      { libelle: "Type de prime catalogue", groupe: OPTIONS, fait: "Relie la règle à une prime du catalogue.", effet: "Donne à la prime ses cotisations et son impôt.", motsCles: ["cotisations", "exonéré", "panier"] },
      { libelle: "Code export paie (facultatif)", groupe: OPTIONS, fait: "Le code de la prime dans un autre logiciel.", effet: "S'imprime entre parenthèses après le libellé. Ne sert à aucun export.", defaut: "Vide.", quand: "Laissez vide." },
      { libelle: "Mode", groupe: OPTIONS, fait: "« Automatique » écrit la prime. « Suggestion » la montre seulement dans l'aperçu. « Désactivée » ne fait rien et garde les réglages.", effet: "Seule une règle automatique arrive sur le bulletin.", motsCles: ["désactiver", "suspendre", "suggestion"] },
      { libelle: "Prime normale / semaine (€)", groupe: ASTREINTE, fait: "Le montant d'une semaine d'astreinte. Les cases voisines donnent le montant de la semaine de Noël et celui d'un pont.", effet: "Une ligne d'astreinte sur le bulletin.", motsCles: ["astreinte", "noël", "pont"] },
      { libelle: "Cumul Noël", groupe: ASTREINTE, fait: "La prime de Noël remplace la prime de la semaine, ou s'y ajoute.", effet: "Change la prime de la semaine du 25 décembre.", defaut: "Remplace la prime normale.", motsCles: ["noël", "astreinte"] },
      { libelle: "Cumul pont", groupe: ASTREINTE, fait: "La prime de pont s'ajoute à la prime de la semaine, ou la remplace.", effet: "Change la prime d'une semaine qui a un pont.", defaut: "S'ajoute.", motsCles: ["pont", "astreinte"] },
      { libelle: "Majoration samedi (0,25 = 25 %)", groupe: ASTREINTE, fait: "Le supplément pour une intervention le samedi d'une semaine d'astreinte.", effet: "Taux horaire × heures forfait majorées × ce supplément.", defaut: "0,25, soit 25 %.", motsCles: ["week-end", "intervention"] },
      { libelle: "Majoration dimanche (1 = 100 %)", groupe: ASTREINTE, fait: "Le supplément pour une intervention le dimanche.", effet: "Même calcul que le samedi.", defaut: "1, soit 100 %.", motsCles: ["dimanche", "week-end", "intervention"] },
      { libelle: "Heures minimum pointées", groupe: ASTREINTE, fait: "Les heures à faire dans la journée pour avoir la majoration.", effet: "En dessous, pas de majoration.", defaut: "1 heure.", motsCles: ["week-end", "intervention"] },
      { libelle: "Heures forfait majorées", groupe: ASTREINTE, fait: "Le nombre d'heures majorées par jour d'intervention.", effet: "C'est toujours ce nombre, quelles que soient les heures faites.", defaut: "1 heure.", motsCles: ["week-end", "intervention"] },
      { libelle: "Franchise km (aller simple)", groupe: ASTREINTE, fait: "Les kilomètres non remboursés à l'aller.", effet: "Change l'indemnité de kilomètres. La distance et la puissance du véhicule viennent de la fiche du salarié.", defaut: "10 km.", motsCles: ["kilomètres", "km", "déplacement", "indemnité kilométrique"] },
      { libelle: "Multiplicateur aller-retour", groupe: ASTREINTE, fait: "2 compte l'aller et le retour.", effet: "Kilomètres au-delà de la franchise × ce nombre × prix du kilomètre.", defaut: "2.", quand: "Normalement jamais.", motsCles: ["kilomètres", "km"] },
      { libelle: "Lien astreinte / week-end", groupe: ASTREINTE, fait: "« Même semaine ISO » : le salarié a travaillé le week-end de sa semaine d'astreinte. « Mois » : une astreinte et un week-end travaillé dans le même mois suffisent.", effet: "Sans ce lien, pas d'indemnité de kilomètres.", defaut: "Même semaine ISO.", motsCles: ["kilomètres", "km"] },
      { libelle: "Fréquence de versement", groupe: ASTREINTE, fait: "Verse l'indemnité une fois par mois, par semaine d'astreinte travaillée le week-end, ou par jour de week-end travaillé.", effet: "Change le nombre d'indemnités de kilomètres. Avec « Nb trajets », rien n'est versé : aucun écran ne permet de donner ce nombre.", defaut: "Une fois par mois.", motsCles: ["kilomètres", "km"] },
      { libelle: "Mode barème", groupe: ASTREINTE, fait: "« Coefficient » : les kilomètres × le prix du kilomètre. « Barème complet » : la formule entière du barème kilométrique.", effet: "Change le montant de l'indemnité de kilomètres.", defaut: "Coefficient.", motsCles: ["kilomètres", "km", "barème kilométrique"] },
      { libelle: "Mois à simuler ou à générer", fait: "Le mois sur lequel jouent les deux boutons.", effet: AUCUN },
      { libelle: "Simuler le mois", fait: "Montre les primes du mois, salarié par salarié.", effet: "Rien n'est écrit.", quand: "Après chaque changement de règle.", motsCles: ["aperçu", "tester"] },
      { libelle: "Générer les saisies", fait: "Écrit les primes dans les saisies du mois.", effet: "Elles arrivent sur le bulletin au prochain calcul.", quand: "Avant la paie, si la préparation automatique est éteinte.", motsCles: ["primes", "saisies"] },
    ],
  },
];
