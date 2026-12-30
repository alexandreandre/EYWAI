import type { CarteDeReglages } from "./types";

const LEGAL = "Onglet Légal";
const CONVENTION = "Onglet Convention";
const PREVOYANCE = "Onglet Prévoyance";
const SANS_BAREME = "Visible seulement sans barème de convention.";

export const CARTES_MAINTIEN: CarteDeReglages[] = [
  {
    id: "maintien",
    onglet: "paie",
    section: "avance",
    titre: "Maintien de salaire",
    fichiers: ["features/company/components/MaintenanceSettingsCard.tsx"],
    role: "Ce que la société paie pendant un arrêt de travail, et qui reçoit les indemnités de la CPAM (IJSS). Trois onglets : Légal, Convention, Prévoyance.",
    reglages: [
      { libelle: "Appliquer le maintien légal", groupe: LEGAL, fait: "Complète le salaire pendant l'arrêt : 90 % puis 66,66 %, pour une durée qui dépend de l'ancienneté.", effet: "Ajoute le maintien au bulletin d'un salarié en arrêt.", defaut: "Allumé.", quand: `Gardez-le allumé : c'est la loi. ${SANS_BAREME}`, motsCles: ["arrêt maladie", "maladie", "complément employeur", "90 %"] },
      { libelle: "Ancienneté minimale maladie (mois)", groupe: LEGAL, fait: "L'ancienneté à avoir pour être maintenu en maladie.", effet: "En dessous, pas de maintien.", defaut: "12 mois.", quand: SANS_BAREME, motsCles: ["un an", "ancienneté", "maladie"] },
      { libelle: "Ancienneté minimale AT/MP (mois)", groupe: LEGAL, fait: "La même chose pour un accident du travail ou une maladie professionnelle.", effet: "En dessous, pas de maintien.", defaut: "3 mois.", quand: SANS_BAREME, motsCles: ["accident du travail", "maladie professionnelle"] },
      { libelle: "Délai de carence employeur (jours)", groupe: LEGAL, fait: "Les premiers jours d'arrêt que la société ne paie pas.", effet: "Pas de maintien ces jours-là. Aucune carence pour un accident du travail ni un congé de maternité.", defaut: "7 jours.", quand: SANS_BAREME, motsCles: ["carence", "3 jours", "7 jours"] },
      { libelle: "Barème de la convention", groupe: CONVENTION, fait: "Applique les taux et les durées de la convention, plasturgie ou métallurgie.", effet: "Change le maintien selon le statut et l'ancienneté. Martine compare chaque mois avec la loi et verse le plus favorable.", defaut: "Aucun.", quand: "Pour une société de la plasturgie ou de la métallurgie. Les réglages manuels reviennent si vous remettez « Aucun ».", motsCles: ["plasturgie", "métallurgie", "0292", "3248", "convention"] },
      { libelle: "Supprimer la carence employeur", groupe: CONVENTION, fait: "La société paie dès le premier jour.", effet: "Plus de jour de carence côté société.", defaut: "Éteint.", quand: SANS_BAREME, motsCles: ["carence", "premier jour"] },
      { libelle: "Carence annuelle unique", groupe: CONVENTION, fait: "La carence ne joue qu'une fois par an.", effet: "Le deuxième arrêt de l'année est maintenu dès le premier jour.", defaut: "Éteint.", quand: SANS_BAREME, motsCles: ["carence", "deuxième arrêt"] },
      { libelle: "Maintien à 100 %", groupe: CONVENTION, fait: "La société garantit tout le salaire.", effet: "Le maintien passe à 100 % au lieu de 90 % puis 66,66 %.", defaut: "Éteint.", quand: SANS_BAREME, motsCles: ["salaire complet", "100 %"] },
      { libelle: "Différenciation selon pathologie", groupe: CONVENTION, fait: "Garantit 100 % pour un accident du travail ou une maladie professionnelle seulement.", effet: "La maladie simple garde les taux de la loi.", defaut: "Éteint.", quand: SANS_BAREME, motsCles: ["accident du travail", "at/mp"] },
      { libelle: "Sans condition d’ancienneté", groupe: CONVENTION, fait: "Tout salarié est maintenu, même embauché la veille.", effet: "Les deux cases d'ancienneté de l'onglet Légal ne jouent plus.", defaut: "Éteint.", quand: SANS_BAREME, motsCles: ["ancienneté", "nouvel embauché"] },
      { libelle: "Carence payée par an (jours)", groupe: CONVENTION, fait: "Les jours de carence que la société paie chaque année.", effet: "Paie ces jours s'ils tombent un jour travaillé. Ne vaut pas pour les cadres.", defaut: "Vide : aucun jour.", quand: SANS_BAREME, motsCles: ["carence", "3 jours", "plasturgie"] },
      { libelle: "Ancienneté minimale (mois)", groupe: CONVENTION, fait: "L'ancienneté à avoir pour ces jours de carence payés.", effet: "En dessous, la carence n'est pas payée.", defaut: "12 mois.", quand: SANS_BAREME, motsCles: ["carence", "ancienneté"] },
      { libelle: "Maintien en jours ouvrés", groupe: CONVENTION, fait: "Compte le maintien sur les jours travaillés, à 7 h par jour plus la part d'heures sup du contrat. Les week-ends ne sont pas maintenus.", effet: "Change le montant du maintien.", defaut: "Éteint : le maintien se compte en jours calendaires.", quand: "Seulement pour retrouver le calcul de votre ancien logiciel.", motsCles: ["jours calendaires", "week-end"] },
      { libelle: "Maintien au-delà de la convention pendant les congés de maternité, de paternité et d’adoption", groupe: CONVENTION, fait: "Garantit le salaire entier dès le premier jour, même quand la convention ne le prévoit pas.", effet: "Ajoute un maintien à 100 % pendant ces congés.", defaut: "Éteint : seule la convention s'applique.", motsCles: ["maternité", "paternité", "adoption", "naissance"] },
      { libelle: "Durée personnalisée (jours, optionnel)", groupe: CONVENTION, fait: "Le nombre de jours maintenus au taux de la convention.", effet: "Remplace la durée de la loi pour ce taux.", defaut: "Vide : la durée légale.", quand: SANS_BAREME, motsCles: ["durée du maintien", "90 jours"] },
      { libelle: "Mode de subrogation", groupe: PREVOYANCE, fait: "Dit qui reçoit les IJSS. Avec subrogation, la CPAM paie la société et le salarié garde sa paie. « Jamais » : la CPAM paie le salarié.", effet: "Avec subrogation, les IJSS sont sur le bulletin. Sans subrogation, elles n'y sont pas.", defaut: "Automatique si maintien applicable.", quand: "À la création de la société.", motsCles: ["subrogation", "ijss", "cpam", "indemnités journalières"] },
      { libelle: "Arrêt sans subrogation", groupe: PREVOYANCE, fait: "« Complément » : la société paie le salaire garanti moins les IJSS que le salarié reçoit. « En entier » : la société paie tout, sans retirer les IJSS.", effet: "Change le maintien des arrêts sans subrogation. En entier, le salarié touche plus que son salaire.", defaut: "Le complément, IJSS déduites : c'est la règle légale.", motsCles: ["ijss", "complément", "double paiement"] },
      { libelle: "Maintien seulement quand le salarié a transmis ses IJ", groupe: PREVOYANCE, fait: "Sans subrogation, attend le montant des IJ avant de payer le maintien.", effet: "Le bulletin signale un maintien en attente. Il est recalculé quand vous saisissez le montant dans le suivi IJSS.", defaut: "Éteint.", quand: "Quand la convention le prévoit, comme en plasturgie.", motsCles: ["ij", "décompte", "ameli", "attente"] },
      { libelle: "Relais prévoyance (jours, optionnel)", groupe: PREVOYANCE, fait: "Le jour d'arrêt où l'assureur prend le relais.", effet: "Aucun effet sur le net : c'est l'assureur qui paie. Martine montre une estimation.", defaut: "Vide : à la fin du maintien de la loi.", motsCles: ["prévoyance", "90 jours", "franchise"] },
      { libelle: "Taux garanti par la prévoyance (% du brut)", groupe: PREVOYANCE, fait: "La part du salaire garantie par l'assureur.", effet: "Sert à la même estimation.", defaut: "Vide : pas d'estimation.", motsCles: ["prévoyance", "80 %"] },
      { libelle: "Réservée aux cadres", groupe: PREVOYANCE, fait: "La garantie de l'assureur ne vaut que pour les cadres.", effet: "Pas d'estimation pour les non-cadres.", defaut: "Allumé.", motsCles: ["cadres", "prévoyance"] },
    ],
  },
];
