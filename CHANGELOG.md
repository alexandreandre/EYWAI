# Journal des versions de Martine

Chaque déploiement du site de paie porte une étiquette `paie-AAAA-MM-JJ.N`, affichée en bas du menu.
Pour chaque changement : trois lignes, en mots d'utilisatrice.

## Pas encore déployé

### Ajouté
- Absences, « Clôture RTT » : en janvier et février, l'encadré propose aussi de reporter sur la nouvelle année les RTT non posés au 31 décembre. Avant, il disparaissait le 1er janvier et les jours avec lui. Un RTT de décembre saisi ou annulé après le report fait revenir le salarié dans la liste : le refaire corrige le solde, sans compter deux fois.
- Fiche d'un salarié, durée ou forfait jours modifié : une case « C'est une correction : valable depuis l'embauche ». La DSN ne déclare alors aucun avenant.
- Aperçu de la DSN : il montre les avertissements que donne la fabrication du fichier, avec le nom du salarié. Avant, il fallait fabriquer le fichier pour les lire.

### Modifié
- RTT des forfaits jours : une embauche en cours d'année reçoit tout de suite son droit jusqu'au 31 décembre, comme chez Quadra. Avant, il montait mois par mois.
- RTT dès 2027 : les congés d'ancienneté n'en changent plus le nombre, le jour de congé en plus et le jour de forfait en moins se compensent. En 2027, un forfait plein donne 15 RTT à Cartol et 11 à LEWIS ; un forfait réduit, sa part.
- Liste de paie et alerte sur l'écart de net : l'écart se juge sans les frais professionnels remboursés.
- Alerte « recalculé avec des valeurs d'aujourd'hui » : elle nomme le mois du bulletin concerné.
- Paie de 2027 : Martine applique les lois et décrets du 30 décembre 2026. Un mois de 2026 refait garde ses règles de 2026.
- CSG des arrêts maladie, des accidents du travail et de l'activité partielle versés dès janvier 2027 : 9,7 % CRDS comprise, dont 6,8 % déductibles. La maternité, la paternité et l'adoption gardent l'ancien taux.
- Réduction générale de 2027 : elle se calcule toujours sur le SMIC du 1er janvier 2026 (12,02 €), comme le décret le demande. Le bulletin l'écrit sous la ligne, sans alerte.
- Prime de partage de la valeur : l'exonération totale continue jusqu'à fin 2027 sous 50 salariés ; à partir de 50, elle joue du 1er janvier au 30 juin 2027. Le plafond de 2027 n'est pas publié : Martine garde 3 000 et 6 000 €, et le dit.
- Indemnités de rupture, départs dès le 1er janvier 2027 : une seule limite d'exonération, 48 900 €, pour l'impôt, les cotisations et la CSG. Pour un départ de 2026 au-delà de 48 060 €, le dossier signale que l'impôt est à vérifier : la loi ne donne pas de date.
- DSN de 2027 : cotisation maladie et réduction générale déclarées aux taux de 2027.

### Corrigé
- Impôt à la source : un taux transmis depuis trop longtemps par la DGFiP se dit au bulletin, et la DSN déclare la grille appliquée, aussi pour les bulletins déjà calculés. Avant, le bulletin passait à la grille sans le dire et la DSN annonçait le taux personnel.
- DSN, transfert d'un salarié dans une autre société du groupe : la fin de contrat se déclare au motif 100, comme le faisait Quadra. Avant, le motif manquait. Il ne se signale plus à part : le contrat continue, la DSN du mois suffit.
- RTT, listes et clôture de la RH : le forfait réduit de la fiche compte. Un forfait de 43 jours embauché en mai a 1,46 RTT en 2026, pas 7,33. Un solde de RTT corrigé à la main se relit tel qu'il a été tapé, forfait réduit et année passée compris. Un salarié dont le départ est saisi reste dans la clôture.
- Import des soldes de congés d'un bulletin : il ne touche plus aux RTT. Avant, dans une société à nombre fixe de RTT, il les remettait à zéro.
- Avantage en nature logement : au-delà de la dernière tranche de salaire, l'avantage compte ; à plusieurs pièces, il vaut leur nombre fois la valeur par pièce. Aucun salarié n'était concerné.
- Prêts aux salariés : une mise à jour du taux d'intérêt légal ne bloque plus les bulletins, et un mois de 2026 refait garde le taux de 2026.
- Congés payés au 1er juin : ce qui reste du N-1 s'ajoute au N-1 suivant, comme chez Quadra, et le droit de l'année close s'arrondit au jour supérieur. Avant, le N-1 non pris aurait disparu le 1er juin 2027, et les jours pris auraient compté deux fois un an plus tard. Aucun solde ne change avant cette date. Une société sans aucun solde repris garde l'ancien calcul pour ses salariés.
- Congés pris d'avance : ils se retirent des droits de l'année suivante au lieu d'être oubliés au 1er juin.
- Jours de fractionnement validés : ils restent au compteur jusqu'à leur prise. Avant, ils s'affichaient en novembre puis disparaissaient en décembre.
- CSE, heures de délégation : un élu ne modifie que ses propres bons, et une journée ne dépasse plus 24 heures.
- Obligation d'emploi de travailleurs handicapés : ouvrir un bilan n'enregistre plus rien, un bilan déclaré se relit tel quel. Les médailles du travail non plus.
- Handicap, contribution et médailles : réservés aux RH. Un salarié ne peut plus les lire.
- Catalogue des primes : « Indemnités complémentaires de prévoyance (part soumise) » revient dans la liste. Une mise à jour automatique l'avait retirée le 1er janvier.

## paie-2027-01-01.1

### Corrigé
- Suivi CET : la page s'ouvre en moins d'une seconde. Avant, elle relisait tout salarié par salarié : 11 à 29 secondes selon la société.
- Suivi CET : les salariés au forfait jours ont leur ligne. Avant, leur solde repris n'apparaissait pas sur cette page.

## paie-2026-12-30.1

### Ajouté
- Mon Entreprise : « Rechercher un paramètre » en haut de la page. Un mot suffit ; Martine dit ce que fait la case, ouvre la bonne carte et y descend.
- Suivi CET : « Modifier le solde » sur la ligne d'un salarié. Le solde saisi remplace l'ancien à la fin du mois choisi, solde de reprise compris.
- Bulletin : chaque jour de RTT, de récupération ou de repos JTC est écrit avec sa date, sans montant. Le net ne change pas.
- Liste de paie, bulletin et validation : chaque alerte porte un lien vers l'écran où corriger (fiche, calendrier du mois, primes, soldes, arrêts, taux). Effectif, taux AT/MP, journée de solidarité : le lien descend jusqu'à la case.
- Formation & Entretiens, Paramètres : cinq modèles d'entretien prêts à l'emploi (collaborateur, cadre, suivi du forfait jours, reprise après une longue absence, état des lieux). Un clic les ajoute à la société, chaque question se modifie. Leurs questions s'écrivent toutes seules dans le compte-rendu.
- CSE, heures de délégation : un compteur par élu et par mois, avec le crédit, le report, les heures reçues ou données et ce qui reste. Une erreur se supprime d'un clic, le titulaire partage ses heures avec un autre élu.
- Réglages des congés payés : un troisième choix, « Maintien, avec régularisation au dixième une fois par an ». Il paie comme le maintien et compare au dixième une fois par an.

### Modifié
- Couleurs de Martine : fond crème, boutons terre cuite, menu clair. Aucun écran ne change de place.
- Menu « Martine Gestion » : le calendrier et le planning n'y sont plus, le calendrier vit dans « Martine Paie ». « Entretiens » et « Formation & talents » ne font plus qu'une entrée, « Formation & Entretiens ». « Augmentations & Promotions » passe avec les outils de paie, les utilisateurs dans l'onglet « Utilisateurs » de Mon Entreprise. Les noms s'affichent en entier, sans « … ».
- Menu « Martine Paie » : le mois n'est plus écrit à côté de « Calendrier » ; il se lit en passant la souris dessus.
- « Exporter la paie » s'appelle « Déclaration / Paiement / Export ».
- Données changées depuis le calcul : le bouton « Recalculer » est bleu. Le bulletin ne se valide pas avant, seul ou en groupe.
- Congés payés au maintien : plus d'alerte sur le dixième en cours d'année. S'il reste dû, il se dit au dernier mois de la période et à la sortie du salarié. Les bulletins absents tiennent en une phrase.
- Bulletin d'un forfait jours : le nombre de jours du forfait est dans la ligne du salaire.
- Temps de travail & HS : « Compteur récup » passe devant et s'ouvre en premier, les onglets ont la même taille.
- Collaborateurs : les personnes parties sont en bas de la liste.
- Note « Choix de la société » : mots neutres et date, sans nommer qui l'a demandé.
- Alerte sur le code PCS-ESE : elle dit le statut et où le changer.
- Entretiens de parcours professionnel : tous les 4 ans, le premier dans l'année de l'embauche, et l'état des lieux tous les 8 ans (loi du 24 octobre 2025). Avant, Martine comptait 2 et 6 ans, et signalait des retards à tort.
- Tableau de bord : « Signatures en attente » retiré, la signature électronique n'est pas branchée.
- Exports, « Charges sociales par caisse », modèle « Détail par organisme » : le PDF reprend la présentation du tableau des charges de Quadra. Base, charges totales, salariales et patronales ; un total par organisme, l'AGS et le chômage à part, l'URSSAF avec et sans le solde de la taxe d'apprentissage ; l'effectif payé et présent, femmes et hommes. Avant, le PDF perdait ses titres de colonnes et arrondissait les taux à deux décimales.
- Même export : la réduction salariale sur heures sup tient sur une ligne, dans les deux modèles. Avant, elle en prenait une par salarié ou presque.
- Réglages DSN : une ligne par personne à contacter, les organismes destinataires se cochent.

### Corrigé
- CET : le choix « Débit HS épargnées : À la validation » est retiré. Le bulletin aurait payé des heures déjà épargnées. Aucune société ne l'avait choisi.
- « Corriger » un bulletin : un lien de la page ou du menu demande avant d'abandonner des corrections non enregistrées. Avant, elles partaient sans rien dire.
- Entretien : le compte-rendu en cours de frappe reste quand on change d'onglet pour relire les questions. Avant, il disparaissait.
- Heures de délégation : « 2h30 » ou « 1:45 » se lisent. Avant, Martine enregistrait 2 h ou 1 h. Un crédit déjà dépassé se dit avant la saisie.
- Alertes : le lien ouvre l'écran que le message nomme (Primes, Arrêts & IJ, avances). Arrêts & IJ s'ouvre au mois du bulletin, sur le salarié.
- Mois d'avant recalculé : le bouton du bulletin suivant est bleu et s'appelle « Recalculer », comme dans la liste.
- Actualiser la page Exports ou Analytics Paie ne renvoie plus à l'accueil.
- Téléphone, une seule société : le bouton du menu est là.
- Fiche salarié, « Accès à l'espace salarié » : un compte jamais ouvert s'affiche « Compte créé, jamais ouvert par le salarié ». Avant, il était dit « activé ». Quand l'invitation ne peut pas partir, la raison est écrite sous le bouton.
- CSE : décocher un élu arrête son mandat à la date du jour. Les heures des mois passés restent justes.
- « Effectif présent » du tableau des charges : un départ annulé ne retire plus le salarié.
- Formation & Entretiens : un sous-onglet (Catalogue, Budget, Obligations légales, Compétences…) s'ouvre. Avant, chaque clic ramenait à « Pilotage ».
- Entretien : les notes RH internes ne sortent plus dans la fiche remise et signée. Le compte-rendu enregistré se rouvre avec son texte ; avant, il se rouvrait vide.
- « Saisir une prime » et « Horaire » : les deux fenêtres ne laissent plus voir l'écran derrière.
- Fiche d'un apprenti : l'enregistrer n'efface plus la date de fin de son contrat. Avant, elle disparaissait à chaque enregistrement, et le bulletin de son dernier mois pouvait compter le mois entier.
- Fiche d'un contrat de professionnalisation : la date de fin du contrat s'y saisit, à la création comme à la modification. La DSN la réclame.
- Changer le type d'un contrat sur la fiche : la date de fin reste quand le nouveau type en a une, et part quand il n'en a pas. À la création, une date saisie avant de repasser en CDI ne part plus.
- DSN : une apostrophe ou un tiret collés dans une ville ou un lieu de naissance sont retirés comme les signes droits. Le fichier sortait, puis aurait été refusé.
- DSN : naissances à Ajaccio ou Bastia écrites « (2A) » ou « (2B) », à Mayotte avant 2007, en Polynésie ou en Nouvelle-Calédonie sous leurs anciens codes, à Monaco : le département et le pays sont justes.
- Avant la paie : une date de naissance impossible ou d'une autre année que le numéro de sécurité sociale, un code postal qui n'a pas 5 chiffres, une fin de contrat avant son début sont signalés. La fin d'un contrat d'avant, reprise du cabinet, ne passe plus pour celle du contrat en cours.
- Réglages DSN : le code postal et la ville de l'émetteur, le nom, le téléphone et l'e-mail du contact comptent dans ce qui manque.
- Signalement d'un nouvel embauché : une mutuelle ou une prévoyance sans numéro de contrat n'y part pas, et c'est dit.

## paie-2026-12-27.2

En ligne le 27/12/2026 (commit 6d8d79a4e).

### Ajouté
- Exports, DSN, « Signalements d'amorçage » : « Nouveaux embauchés ». Un signalement par salarié entré dans le mois, avec son contrat et sa mutuelle, sans aucun montant. Il rend son taux d'impôt sous 5 jours. Un salarié dont la fiche est incomplète est nommé, avec ce qui manque ; les autres partent quand même. Ce qui reste à vérifier est dit aussi : mutuelle reprise des collègues, nationalité vide, second contrat du mois.

### Corrigé
- DSN : un salarié né outre-mer part en « 97 », France, même si son lieu de naissance porte « (974) » ; né en Nouvelle-Calédonie, en Polynésie ou à Wallis-et-Futuna, en « 98 » avec son pays. Un numéro de sécurité sociale corse (2A, 2B) est accepté. Avant, l'un et l'autre faisaient refuser toute la DSN.
- DSN : un contrat de professionnalisation porte son dispositif (61), un stage sa nature (29). Leur date de fin est demandée sur la fiche, comme pour un CDD.
- Avant la paie : un lieu de naissance, un code postal ou une ville vides sur la fiche sont signalés, car la DSN serait refusée.
- DSN : une apostrophe ou un tiret collés depuis un autre logiciel ne bloquent plus le fichier. Un caractère que la DSN ne connaît pas est nommé, avec la valeur à corriger, sur la fiche ou dans les réglages de la société.
- Réglages DSN : le NIC de l'émetteur et le téléphone de son contact, obligatoires, comptent dans ce qui manque.
- DSN : le pays de naissance d'un salarié né à l'étranger se lit dans son numéro de sécurité sociale (table de l'INSEE). Avant, un salarié embauché depuis la reprise n'en avait pas, la fiche n'a pas de case pour le saisir, et net-entreprises aurait refusé la DSN.
- Avant la paie : une augmentation datée d'après le mois ne met plus son brouillon « À recalculer ». Le bulletin est recalculé à part ; s'il est identique, il reste à jour.

## paie-2026-12-27.1

En ligne le 27/12/2026 (commit 725000272).

### Ajouté
- Fiche d'un CDD commencé une année d'avant : « Brut de ce contrat payé avant Martine ». Ce montant s'ajoute à la base de la prime de précarité (10 % de tout le brut du contrat, art. L1243-8). Sans lui, la prime ne comptait que l'année reprise ; le bulletin de fin de contrat le demande.

### Modifié
- Compteur de modulation, temps partiel : les heures que le compteur paie sortent en « Heures complémentaires », à 10 % jusqu'au dixième du contrat compté sur la période de modulation, à 25 % au-delà (convention de la métallurgie, art. 117.2). Avant, elles sortaient en heures sup à 25 %, avec une réduction patronale qui n'est pas due.
- Compteur de modulation, passage de temps plein à temps partiel, ou l'inverse : chaque heure garde le nom du contrat où elle a été faite (heure sup à temps plein, complémentaire à temps partiel). Celles du contrat en cours sont payées d'abord.
- Compteur de modulation, temps partiel : des heures complémentaires tapées au bulletin sont retirées du compteur, comme les heures sup. Les heures sup que le compteur devait payer restent payées.
- Avant la paie : le message du compteur dit « heures complémentaires » pour un temps partiel, avec la part à 25 %.
- Compteur de modulation, fin de période ou départ : si des heures tapées à la main laissent un reste au compteur, une alerte du bulletin le dit. Avant, ce reste n'était ni payé ni signalé.
- Compteur de modulation : corriger directement la quantité d'une ligne d'heures sup ou complémentaires affiche que le compteur ne suit pas, et renvoie vers « Heures du mois ».

### Corrigé
- Prime de précarité : un CDD commencé l'année de la reprise ou après, et fini l'année d'après, n'affiche plus l'alerte « base à vérifier ».
- Prime de précarité d'un CDD qui suit un autre contrat la même année : le contrat d'avant n'est plus retiré de la base quand la reprise ou Martine ne l'y avait pas mis.
- Solde de tout compte d'un CDD : le rappel de la prime de précarité prend la même base que le bulletin (cumuls repris compris), au lieu d'estimer au salaire les mois payés par l'ancien logiciel.
- Prime d'ancienneté de la métallurgie : elle compte aussi les heures complémentaires du mois (art. 142, « varie avec l'horaire de travail »).
- Compteur de modulation : un mois refait, ou un compteur corrigé à la main, met « À recalculer » les bulletins des mois suivants qui en dépendent. Avant, décembre pouvait payer un ancien solde sans le dire.
- Compteur de modulation : « Recalculer » continue tout seul sur le mois suivant quand seul le compteur a changé ; un mois suivant validé est signalé, jamais recalculé.
- Compteur de modulation : un bulletin validé est aussi comparé sur les heures qu'il pose au compteur, plus seulement sur ses montants. Un bulletin dont les heures ont disparu du compteur (recalcul interrompu) passe « À recalculer ».
- Compteur d'heures : changer son réglage (plafond, période, règle de la société ou du salarié) met « À recalculer » les brouillons calculés après cette version ; les validés ne bougent pas.
- Réglages DSN, « Contrats complémentaires » : recharger la page juste après « Enregistrer » ne montre plus l'ancienne liste.

## paie-2026-12-26.1

En ligne le 26/12/2026 (commit 22fa7d921).

### Ajouté
- Barre latérale : « Exporter la paie » juste sous « Lancer la paie » ; après une validation de bulletins, le message propose l'export.
- Site de test : tous les onglets sont ouverts, plus seulement ceux de la paie.
- Paramètres de la société, carte « Arrondi des pointages » : « Compter une arrivée en avance en heures sup ». De 20 min à 2 h avant le poste, les heures comptent depuis l'arrivée, montée au quart d'heure.
- Prime d'assiduité : au forfait jours, seules les absences la font perdre. Case « Signaler les heures manquantes » : un jour plus court que prévu, sans absence, rend la prime « à vérifier » sans la retirer.
- Compteur de modulation reporté : le dernier mois de la période paie tout le solde positif en heures sup et remet le compteur à 0 ; un manque est effacé sans retenue. La carte « Heures supplémentaires » dit la période et son mois de départ.
- Fiche du salarié : « Nouvelle durée à partir du ». Une durée qui change en cours de mois vaut à partir de sa date, au bulletin, au compteur et dans la DSN.
- Fiche du salarié : note jaune « Choix de la société », pour un choix hors cadre légal décidé par la société. Rien ne change au bulletin.
- Réglages DSN : section « Contrats complémentaires », modifiable, et « Lire une fiche de paramétrage » de l'organisme (même scannée) ; rien n'est écrit avant « Enregistrer ».
- Onglet DSN : carte « Essai de l'API net-entreprises », limitée à l'environnement de test de net-entreprises, avec un fichier d'essai seulement. Sans compte de test posé sur le serveur, tout est simulé, et l'écran le dit.
- Onglet DSN : carte « Signalements d'amorçage » (changement de logiciel), un signalement par salarié, pour recevoir les taux d'impôt à la source.
- Export « Charges sociales par caisse » : choix du modèle, « Comme Quadra » ou « Expert-comptable » (code DUCS, nombre de salariés, total par caisse, impôt à la source sur une ligne), en Excel et en PDF.
- Paramètres de paie : « Retenue d'une absence » : « Lissée » (salaire ÷ 151,67 h, au forfait ÷ 21,67 j ; comme avant) ou « Réelle » (salaire ÷ heures ou jours ouvrés du mois).
- Aperçu de la DSN : les salariés dont le bulletin n'est pas validé sont nommés.

### Corrigé
- Lecture par l'IA (relevés de pointage, fiches, règles de convention) : le modèle utilisé n'était plus servi, la lecture échouait.
- Relevés de pointage : un jour sans sortie badgée garde le retard de l'arrivée (il était perdu, et la prime d'assiduité gardée à tort).

## paie-2026-12-25.1

En ligne le 25/12/2026 (commit 108e04655). Regroupe aussi ce qui est parti du 14/11 au 21/12 sans être reclassé ici.

### Ajouté
- Menu Gestion : « Augmentations & Promotions » est ouvert à tous les comptes. Une hausse s'y applique à un salarié ou à plusieurs d'un coup, avec simulation avant de valider.
- Paie du mois : « Régénérer » est toujours sur la ligne d'un brouillon, même quand Martine ne signale rien à recalculer. Un bulletin validé se débloque d'abord ; un bulletin retouché à la main se refait depuis « Modifier », qui prévient avant de remplacer.
- Prime « Indemnités complémentaires de prévoyance (part soumise) » : pendant un arrêt, elle compte comme un maintien dans la réduction générale. Saisie en prime libre, une alerte le dit.
- Paramètres de la société, Déclarations, carte « Réglages DSN » : l'émetteur et les contacts de la DSN se voient et se corrigent, et l'Urssaf qui encaisse se saisit (son SIRET à 14 chiffres, l'IBAN et le BIC du prélèvement ; un n° de compte cotisant à 18 chiffres est refusé avec l'explication). « Reprendre une DSN déposée » les remplit depuis un fichier déjà envoyé, refusé s'il est d'une autre société. Une société créée dans Martine peut enfin produire sa DSN.
- Alertes du bulletin et revue du mois : une alerte mutuelle, prévoyance ou IBAN porte un lien « Corriger sur la fiche » qui ouvre la fiche du salarié en modification ; l'alerte d'effectif mène aux paramètres de paie de la société.
- Forfait jours : la prime « Rachat de jours de repos » se calcule avec le nombre de jours et la majoration, et le bulletin applique l'allègement de cotisations et d'impôt au-delà de 218 jours. Un forfait dépassé se signale sur le bulletin.
- Arrondi des arrivées et des départs des relevés de pointage, réglable par société ; retard affiché au calendrier, et prime perdue si la règle le dit. Sans réglage, rien ne change.
- « Valider les bulletins prêts » : liste à cocher, un salarié décoché reste en brouillon.
- Fiche du salarié, carte « Contrats » : « Prolonger le CDD », « Passer en CDI » et « Préparer la sortie », au même endroit. À 30 jours de la fin, la carte demande ce qui se passe ; fin dépassée, elle le dit en rouge. La loi se vérifie à la saisie (2 renouvellements, 18 mois), sans bloquer.
- Passage en CDI : ancienneté gardée, pas de prime de précarité, et la DSN déclare l'ancienne nature du contrat (bloc « Changements contrat »).
- Un CDD déjà renouvelé avant Martine (fin plus tardive que celle de l'ancienne DSN) compte ce renouvellement : le suivant est le 2e, l'historique dit « fait avant Martine ».
- Arrêts & IJ, détail d'un arrêt : « Modifier la nature ou la subrogation ». La nature (maladie, accident du travail…), le type d'arrêt et la subrogation se changent sans annuler l'arrêt : jours, pièces et IJ saisies restent, le bulletin du mois passe « À recalculer ».
- Plannings permanents : « Appliquer modèle », « Ce mois et tous les suivants » assigne un modèle à des salariés sans le refaire chaque mois. Un plan sans date de fin se prolonge tout seul, un an d'avance ; « Générer » vaut pour toutes les années, et plus seulement 2026. Le planning s'arrête avec le contrat et reprend si le contrat est prolongé.
- « Débloquer » sur la page d'un bulletin validé : il repasse en brouillon, se corrige, se régénère, puis se valide de nouveau. La version validée et le motif restent dans l'historique. Le salarié ne voit plus le bulletin jusqu'à la nouvelle validation. Une version déjà reçue par le salarié ne sort jamais de l'historique, et son bulletin ne se supprime plus.
- Apprenti ou contrat de professionnalisation payé en pourcentage du SMIC : après une hausse, le bulletin dit que la fiche est restée au SMIC d'avant, donne le nouveau montant et où le changer. Sans bloquer.

### Corrigé
- Bulletin imprimé : le motif d'une correction ou d'une régularisation saisie à la main ne s'imprime plus, ni l'astérisque, ni la valeur calculée par Martine. Le motif reste dans Martine, sur la ligne et dans l'historique.
- Exports : le bouton des cartes dit « Préparer » (et non « Configurer »), et l'onglet « Déclarations » devient « Autres déclarations », pour ne plus le confondre avec la DSN.
- Janvier 2027 : le plafond de la Sécurité sociale (4 075 € par mois) et les indemnités journalières maximales suivent l'année du bulletin et de l'arrêt, sans attendre la mise à jour des taux. Un bulletin de 2026 refait en 2027 garde 4 005 €.
- Générer un planning n'efface plus l'activité partielle, l'école ni les congés repris de l'ancien logiciel : seuls les jours de travail, de repos et fériés se remplacent.
- Mise à jour automatique des taux : une année à trois smic se lit juste (la hausse du 1er décembre 2026 avait été manquée).
- Export comptable : « Remboursement frais de transport » va au compte des frais de transport.
- Import d'une DSN, contrats au-delà de 35 h (39 h par exemple) : la fiche dit maintenant que le salaire lu est celui de 35 h (« Salaire saisi pour 35 h »). Les heures sup du contrat étaient retirées deux fois et le salarié sous-payé.
- Retraite progressive, cotisations sur un temps plein : le forfait à temps plein est celui de la société (214 jours par exemple) quand il est sous 218, la CET et l'Apec portent sur le seul supplément, et la limite de 1,7 SMIC de la retraite de base vaut aussi quand le salaire temps plein est saisi à la main.
- Activité partielle : la ligne du complément s'appelle « Maintien employeur activité partielle ».
- Compteur de récupération : les écrans disent la règle de la société, une heure pour une quand le compteur de modulation est reporté.
- Arrêts & IJ : un arrêt importé (DSN, ancien logiciel) affiche la subrogation qui s'applique, celle de la règle de la société, et non « non » d'office.
- Un arrêt posé avec « Subrogation : non » garde ce choix, même quand il est validé par un autre chemin que la fenêtre de saisie.
- Congé supplémentaire de naissance : il n'acquiert plus de congés payés (la loi ne le compte comme du travail que pour l'ancienneté), et le dixième ne reconstitue aucun salaire pour lui. L'avis « à vérifier » du bulletin devient une phrase sûre.
- Onglet « Détail » et état récapitulatif : un jour de congé retire ses heures (6,20 ou 7 h), et non 1 h.
- Premier bulletin après la reprise d'une société : une absence non payée de la fin du mois précédent, que l'ancien logiciel n'avait pas retenue (il s'arrêtait vers le 20), est maintenant retenue. Celle qu'il avait déjà retenue ne revient pas.
- Contrats à l'heure : une absence se retient au taux de base, comme au cabinet. Au-delà de la moitié du mois, jamais plus que les jours non travaillés.
- Poser une récupération : « Journée », « Demi-journée » ou « Heures » se choisit à l'écran. Une journée retire les heures prévues ce jour-là. Les heures posées se voient au calendrier.
- Congés d'ancienneté : ils s'ajoutent au N-1 le 1er juin, et ne comptent plus deux fois dans un solde repris de l'ancien logiciel (LEWIS, Cartol). Allumer ou éteindre le réglage ne change plus ces soldes.
- Tableau des congés du bulletin : « Total pris » compte les jours pris avant Martine, lus sur le dernier bulletin de l'ancien logiciel, puis ceux posés dans Martine. Même chose pour les RTT.
- Régler les congés payés au maintien sur une société : seuls les brouillons avec des congés passent « À recalculer », plus tous ceux de la société.
- Événement familial au bulletin : une ligne avec la période et le nombre de jours, suivie du maintien de salaire, pour tous les salariés. Aux heures, un événement posé par « Nouveau congé » n'y apparaissait pas.
- Poser un congé payé, un RTT, un JTC ou un sans solde : « Journée », « Matin » ou « Après-midi » se choisit à l'écran, pour tous les jours à la fois.
- Forfait jours : une demi-journée posée compte 0,5 jour travaillé, se pose aussi au calendrier, et un sans solde d'une demi-journée ne retient plus la journée entière.
- Relevés de pointage arrondis : un badge oublié en journée ne coupe plus les heures ; si l'arrivée et la sortie sont badgées, la journée est comptée, et le calendrier le dit.
- Relevés annotés (« +1 », badge oublié) : les salariés s'enregistrent sans case à cocher, leurs annotations restent affichées.
- Relevés de pointage arrondis : une sortie badgée 1 ou 2 minutes avant l'heure pile ou la fin du poste compte pour elle (11 h 59 compte 12 h, et non 11 h 45). 12 h 10 donne toujours 12 h.
- Un arrêt remplace l'activité partielle, l'absence non payée ou l'école au calendrier ; l'annuler rend le jour d'avant.
- Bulletin et onglet Détail : plus de « (import DSN) », classe de la métallurgie lisible, mutuelle nommée. Tableaux PDF : ni nom ni montant coupé.
- DSN à partir de janvier 2027 : la retraite progressive se déclare comme la norme 2027 le demande, en heures comme au forfait jours (cotisations sur un temps plein, bloc « Aménagement du temps de travail »). Les signalements d'arrêt, de reprise et de fin de contrat suivent la norme du jour d'envoi : celle de 2026 tant que la date d'ouverture de la nouvelle n'est pas connue, et Martine le dit dès le 1er janvier. Rien ne change pour les DSN de 2026.

### Retiré
- Création d'un salarié : le dépôt du questionnaire d'embauche, qui se lisait mal. Le contrat et le RIB se déposent toujours.

## paie-2026-11-13.4

### Calendriers : bulletins et planning pendant un enregistrement
- Calculer un bulletin pendant qu'une autre personne enregistre le calendrier du même salarié et du même mois : Martine attend la fin de cet enregistrement pour écrire les cumuls du mois, au lieu de laisser le bulletin sans ses cumuls.
- Verrouiller une semaine de planning dans le même cas : les heures des postes arrivent bien dans la paie, sans effacer ce que l'autre personne vient d'enregistrer.
- Supprimer un bulletin efface aussi ses cumuls du mois, même pendant un enregistrement.
- Générer les calendriers depuis un modèle dans le même cas : la génération reprend après l'enregistrement en gardant ce qui vient d'être saisi, sinon un message clair.

## paie-2026-11-13.3

### Calendriers : saisies simultanées, suite
- Une absence validée pendant qu'une autre personne enregistre le même mois attend la fin de cet enregistrement, puis arrive bien au planning ; sinon un message clair, et rien n'est écrit.
- Valider des heures sup de badgeuse dans le même cas : les heures sont ajoutées une seule fois, ou la décision revient à l'état d'avant avec un message.
- Un onglet ouvert avant la version du 13/11 ne peut plus appliquer un modèle sans contrôle : il demande de recharger la page. Le guide et l'aide du calendrier renvoient à l'onglet « Corriger » pour déclarer les heures sup.

## paie-2026-11-13.2

### JTC
- Marquer les salariés concernés par les JTC ne fait plus passer leurs bulletins « à recalculer ».

## paie-2026-11-13.1

### Onglet « Corriger » de retour
- L'onglet « Corriger » refait le 11/11 (crayon, poubelle, « Ajouter une ligne », net avant/après) avait disparu avec la version du 11/11 au soir ; il est revenu.

### Calendriers et saisies du mois (retours du 12 novembre)
- Un repos ou une récupération suivie hors Martine se choisit au calendrier : prévu à zéro, pointages conservés, aide au choix du motif et légende complétée.
- Les saisies groupées gardent le repos à zéro ; l'enregistrement du prévu précède celui du réel pour contrôler les heures contre le bon motif.
- Les saisies peuvent porter une période Du/Au imprimée au bulletin ; suivi des imports DSN borné à la reprise de la société, fenêtres et avertissements plus lisibles, pauses payées/non payées expliquées et en-tête « Date ancien » reconnu à l'import.

### DSN et lisibilité (recette du 12 novembre)
- Une DSN déjà reçue après la reprise reste consultable ; la révocation actualise le dernier mois importé et les mois attendus restent comptés jusqu'à la reprise.
- Le modèle de semaine garde son titre et ses boutons visibles sur un écran bas ; le commentaire et le total restent lisibles sur mobile, avec des champs identifiés par jour.
- Les avertissements des bulletins gardent une largeur lisible avec leurs actions ; les pauses non payées sont nommées dans le contrôle des heures nettes.

### Revue de l'import d'ancienneté
- Une ligne décochée reste exclue de l'enregistrement ; une association manuelle montre les dates du salarié choisi et demande une confirmation.
- Les dates impossibles et les lignes multiples confirmées pour un même salarié sont refusées ; une date déjà identique ne provoque pas une seconde écriture.
- L'écran conserve les refus à corriger et ignore une analyse reçue après un changement de société ; la date d'embauche reste conservée.

### Calendriers : changements de contexte et enregistrement
- Une réponse tardive de chargement ou de copie ne remplace plus le calendrier d'un autre salarié, mois ou société ; les deux vues annuelles suivent aussi le contexte affiché.
- Un double clic lance une seule sauvegarde dans le calendrier ouvert ; les étapes gardent leur société d'origine et les retouches faites pendant l'enregistrement restent à sauvegarder.
- Un échec précise ce qui a été confirmé avant l'erreur ; le panneau n'annonce une réussite qu'après l'enregistrement et le calcul. Une copie retardée laisse les retouches en place et invite à la relancer.

### Calendriers : saisies simultanées
- Si le mois a changé depuis son ouverture ou qu'une autre saisie ou génération est en cours, l'enregistrement est refusé et le brouillon reste visible.
- Le rechargement demande confirmation avant de remplacer les retouches ; les copies et modèles utilisent la même protection, y compris pour annuler une action.
- Une action groupée attend tous les enregistrements lancés avant d'annoncer son résultat ; une ligne non confirmée ne compte plus parmi les calendriers prêts pour la paie.

## paie-2026-11-11.7

### Périmètre coché par Elsa, lot 1 (paie de novembre)
- Plus de blocage à la génération pour une prévoyance cadre ou une mutuelle manquante : le bulletin se calcule et l'alerte apparaît dans les points à voir, avec le geste à faire (« … puis recalculez »).
- Mois sans aucun pointage : Martine paie les heures prévues au planning et le dit sur le bulletin (« Aucun pointage en 10/2026 … importez ou saisissez ses heures, puis recalculez »).
- Acompte au-delà de la moitié du net : la RH peut l'accorder ; l'écran rappelle la règle (Code du travail L3242-1 et L3251-3) et garde le motif. Un salarié reste limité à la moitié.
- Cotisations : chômage, AGS et APEC plafonnés à 4 plafonds de la Sécurité sociale (16 020 € par mois, régularisés sur l'année) ; abattement CSG de 1,75 % limité à 4 plafonds. Apprentis d'une société de moins de 11 salariés : plus de formation professionnelle ni de taxe d'apprentissage. CDD saisonniers : plus de contribution CPF-CDD.

## paie-2026-11-11.1

### Lisibilité (passe de vérification du 11/11)
- Congés d'ancienneté : le barème en place se voit (« Barème appliqué : Métallurgie (IDCC 3248) », bouton plein et coché) ; plus de code technique à l'écran.
- Départ : « Documents à revoir » nomme l'attestation de portabilité en clair.
- Code PCS-ESE : le métier et la proposition de Martine restent lisibles sur la ligne surlignée.

## paie-2026-11-10.9

### Corriger librement un bulletin : chaque ligne, un mois passé, la DSN (page client du 10/11)
- Onglet « Bulletin » : chaque ligne propose « Corriger » (ce mois) ou « Régulariser un mois passé », qui ouvre la bonne carte de l'onglet « Corriger », pré-remplie.
- Régularisations de cotisation et d'heures : période corrigée (« À partir du bulletin de … jusqu'au bulletin de … »), imprimée sur la ligne (« – 07/2026 à 09/2026 ») ; la DSN déclare la régularisation aux dates de ces mois (bases et cotisations, rémunérations), à parts égales sur plusieurs mois.
- Temps partiel : carte « Heures complémentaires du mois » (10 % puis 25 %) à la place des heures sup ; et partout, montants tapés avec un point ou une virgule (cartes de correction, primes, notes de frais).

### Calendrier et congés (page client du 10/11)
- Un modèle de semaine applique exactement ses heures : une case vide vaut 0 h, plus jamais 8 h ; la fenêtre montre le modèle choisi et son total. « Réel = prévu » recopie aussi un jour prévu à 0 h ; au forfait jours, il pose 1 ou 0 sans alerte d'unité.
- La ligne « à saisir » nomme les jours en cause, la case est cerclée de rouge ; les jours après l'arrêté des variables ne sont plus en rouge.
- Après une sortie : jours grisés « Sorti(e) · 0 », salarié retiré du calendrier et du choix d'un congé le mois suivant. Un congé validé se modifie (bouton « Modifier ») ; une demi-journée se pose depuis le calendrier.

### Départs et congés payés
- Bulletin de sortie : période arrêtée au dernier jour du contrat, mention « Bulletin de sortie », compteurs de congés à zéro quand l'indemnité est versée ; le planning après la sortie n'entre plus dans le calcul.
- Acquisition des congés : une absence non rémunérée ou un congé sans solde n'acquiert plus de congés (moins de 20 jours travaillés dans le mois : prorata).
- Documents d'un départ supprimé : les brouillons orphelins ne s'affichent plus.

### Bulletin et fiche
- Forfait jours : bloc « Jours travaillés : 22 sur 216 » (cumul de l'année) ; « Cumul heures » renommé « Heures retenues pour la réduction générale ».
- Une seule ligne « Autres contributions dues par l'employeur » et une seule ligne « Remboursement de frais » ; le détail reste dans le bulletin enregistré, les exports et la DSN. Notes de frais : catégorie « Téléphone ».
- Fiche : date d'ancienneté et nom d'usage saisissables, imprimés sur le bulletin.

### Règles et heures
- Congés d'ancienneté : le préréglage métallurgie s'enregistre (migration) ; un refus de la base donne un message clair. Code PCS-ESE : recherche mot à mot (« peintre industriel » trouve 674a).
- Jour sans solde rattrapé dans la même semaine : plus de retenue ni d'heures sup payées en double.

## paie-2026-11-10.8

### Régularisation d'heures d'un autre mois (demande d'Elsa, Lyon)
- Onglet « Corriger » du bulletin, carte « Régularisations d'heures » : mois d'origine, taux (normal, heures sup, complémentaires), nombre d'heures (négatif pour reprendre), motif ; le taux horaire du mois d'origine se donne s'il a changé.
- Le bulletin imprime une ligne à part, par exemple « Régularisation heures sup 25 % – 09/2026 », en plus des heures du planning : les heures sup gardent leur réduction salariale et leur exonération d'impôt, la réduction générale compte ces heures.
- Refusée au forfait jours et pour un mois postérieur au bulletin ; revient ou part avec les versions de l'historique ; comptée dans la liste de contrôle.

## paie-2026-11-09.10

### Fin de CDD : minimum légal de l'indemnité de congés
- L'indemnité de fin de CDD ne descend plus sous le dixième de la rémunération du contrat, congés déjà payés déduits (L1242-16). Le bulletin le dit.
### Lot légal 7 (décision d'Alexandre du 09/11, montants Colorplast autorisés sur ces lignes)
- Plafond de la Sécurité sociale : seules les journées entières sans aucun maintien le réduisent, en jours calendaires ; l'alerte « plafond réduit malgré un maintien » disparaît (R-278).
- Retenue d'absence à l'horaire réel du mois (salaire / jours ouvrés du mois), le maintien au même taux ; réglage `methode_retenue_absence` à `taux_moyen` si une convention l'impose (R-381).
- Crédit de repos : seules les heures accomplies comptent ; les heures structurelles d'une semaine avec férié, congé ou absence n'y entrent plus (R-300).
- Heures sup exonérées d'impôt : le plafond de 7 500 € compte le brut moins la seule CSG déductible (6,8 %). Le net imposable ne change pas sous le plafond (R-361).

## paie-2026-11-09.9

### FNAL des sociétés de moins de 50 salariés
- Le FNAL à 0,10 % s'arrête au plafond de la Sécurité sociale, sur le bulletin et le simulateur. Seuls les salaires au-dessus du plafond changent, à la baisse côté employeur.

## paie-2026-11-09.8

### Lot moteur 5 (aucun montant ne change aujourd'hui)
- Temps partiel thérapeutique : l'IJ estimée n'est plus réduite de la quotité ; elle est limitée à la perte de gain (aucun arrêt de ce type dans Martine à ce jour).
- Reprise après un arrêt d'au moins 30 jours avec des congés restants : alerte au bulletin pour informer le salarié et rappeler le report de 15 mois.
- CDD de trois mois au plus, dispensé de mutuelle : alerte DSN sur le versement santé, que Martine ne calcule pas. Dispense de prévoyance d'un non-cadre : dite sur la fiche.
- Bulletin : à partir de janvier 2027, libellés et ordre du modèle définitif de l'arrêté ; plus de ligne « dont évolution ». Les bulletins de 2026 ne changent pas.

## paie-2026-11-09.7

### Calcul du mois : ce que le bulletin dit désormais (aucun montant ne change)
- Un arrêt d'un mois passé modifié marque « À recalculer » les bulletins d'un mois avec arrêt (limite annuelle du maintien).
- Compensation entre semaines : une semaine pointée entièrement à 0 h est signalée au bulletin.
- Plafond de la Sécurité sociale réduit alors qu'un maintien de salaire est versé : alerte au bulletin.
- Recalculer un mois passé dit quand la fiche ou les réglages ont changé depuis son dernier calcul.
### Conventions et primes
- Métallurgie : un arrêt pour une autre cause qui commence le lendemain, sans reprise du travail, n'ouvre pas de nouveau crédit de maintien.
- JTC de Mont Blanc : le calcul de janvier ne retient que les salariés marqués atelier ; une fiche sans marque est signalée et n'est pas écrite.
- Plasturgie : le bulletin annonce un délai de deux à six mois pour prendre la récupération.
- OD de paie : avance, acompte sur salaire et acompte sur prime ont chacun leur compte ; l'indemnité complémentaire de prévoyance a sa famille.
### Titres-restaurant (aucun montant ne change)
- La part salariale retirée du net se lit sur le bulletin et dans l'extraction comptable ; aucune fiche n'en a aujourd'hui de nombre renseigné.
### Connexion et activation
- Les pages publiques (connexion, mot de passe oublié, activation) refusent les essais en rafale depuis une même adresse.
### Cloisonnement entre sociétés (aucun montant ne change)
- Un test parcourt toutes les routes : une route métier qui ne contrôle pas la société fait échouer la suite.
- Refermé : tickets support, repos compensateur, trois lectures de réglages d'absences, import badgeuse groupé, modification et suppression d'un pointage, compte épargne-temps d'un salarié, participants CSE, modèles de rôle, retour en attente d'une absence.

## paie-2026-11-09.6

### Échéances de fin 2026 et 2027 (sans changement de montant sur l'existant)
- Versement mobilité : le taux se lit au mois du bulletin ; si le barème ne connaît pas ce mois, le bulletin le dit.
- Effectif : alerte quand un seuil de 11, 20 ou 50 est franchi depuis moins de cinq ans.
- Relevé automatique de la réduction générale : un coefficient maximal ne peut plus être pris pour Tdelta.
### Sorties, congés d'ancienneté et DSN
- Plasturgie et métallurgie : Martine calcule le minimum de la convention au licenciement, à la rupture conventionnelle, au départ et à la mise à la retraite, et verse le plus élevé ; ce qu'elle ne calcule pas est dit à l'écran.
- Les indemnités de rupture ne comptent plus dans la base du dixième des congés.
- Plasturgie : les congés d'ancienneté sont réservés aux cadres, comme le prévoit la convention.
- DSN : un message prévient pour le congé parental et assimilés, le solde Urssaf d'avril, la participation d'un ancien salarié, les employeurs multiples et le mois précédent d'une fin de contrat.
### Bulletin : mentions et alertes d'avant-paie (aucun montant ne change)
- Sans convention collective (MAJI, Zone 404) : plus de ligne Classif/Coeff vide, le pied renvoie au Code du travail pour les congés et le préavis. Bulletin au forfait : le nombre de jours du forfait est imprimé.
- Dès 7 h de repos au crédit (récupération et repos obligatoire cumulés), le bulletin notifie le droit et le délai de deux mois. Le compte épargne-temps a son compteur au pied du bulletin.
- Nouvelles alertes : prévoyance d'un cadre sous 1,50 % de la tranche A (part santé comprise, aussi sur la fiche), travail le 1er mai sans indemnité, rachat de jours de repos que Martine ne sait pas traiter.

## paie-2026-11-09.5

### DSN : changement de convention collective
- Quand la convention d'un salarié change sur sa fiche, la DSN déclare l'ancienne au 1er du mois (bloc Changements Contrat) ; l'aperçu le signale. Zone 404 en a besoin en novembre, de « sans convention » à Syntec.
- Le SMIC retenu d'un bulletin ancien, recalculé à partir des cumuls, n'est plus déclaré négatif quand le cumul était reparti de zéro : Martine signale le bulletin à recalculer.
### Bulletins remis au salarié
- Si l'e-mail annonçant un bulletin n'a pas pu partir, le salarié est relancé au passage suivant, sans seconde alerte dans son espace.
### Sortie, corrections et contrôles (sans changement de montant sur l'existant)
- Bulletin de sortie : alerte si un solde de congés reste sans indemnité, si un compte épargne-temps a un solde à payer, ou si un solde de modulation est suivi hors de Martine.
- Le dossier sans compteurs de congés dit que son dixième est à vérifier.
- Heure sup d'une société à compteur et paiement du solde de récupération : la ligne renvoie au bon geste au lieu d'être corrigée. La ligne de congés prévient que le solde ne suit pas.
- La carte de récupération défait son geste si le recalcul échoue.
- Validation refusée si l'état du bulletin ne se lit pas.
- Plus de phrase « plus favorable que le dixième » quand le dixième n'a pas été comparé.
- Apprenti de 21 ans et plus : alerte sous le minimum conventionnel.
- Retenue d'IJSS saisie au-delà du garanti : alerte.
- Création d'une fiche refusée si le NIR est déjà connu de la société, même saisi sans sa clé.
- Contrepartie en repos à 50 % à 20 salariés pile ; réglage des paniers dans le net social aussi au forfait (aucune société à 20, aucun forfait avec panier aujourd'hui).

## paie-2026-11-09.4

### Alertes et contrôles sans changement de montant
- Une participation ou une prime de partage ne déclenche plus de fausse alerte critique sur le brut du bulletin.
- Un arrêt de travail illisible à la génération se dit sur le bulletin : une prolongation a pu partir comme un nouvel arrêt.
- Un maintien calculé sans taux horaire lisible se dit sur le bulletin, au lieu de partir à 0 € sans rien dire.
- Un compteur de repos compensateur non recalculé après un bulletin se dit sur ce bulletin.
- Un rappel de maintien saisi en prime libre est signalé : la réduction générale baisse tant qu'il ne passe pas par la prime du catalogue.
- Une prime saisie à la main au même montant qu'une prime de règle automatique est signalée, au cas où elle serait payée deux fois.
- Au premier mois calculé après la reprise, un écart entre la réduction générale déjà appliquée et les cumuls repris est signalé sur le bulletin.
- Un arrêt qui se termine à la fin du mois sans suite saisie le mois suivant est signalé à l'avant-paie : sinon le mois part payé plein.
- La CSG d'une participation ou d'une prime de partage se corrige dans la carte « Régularisations de cotisation », comme le disait la ligne du bulletin.
### DSN : ce qui ne se lit pas arrête le fichier
- Si le paramétrage DSN de la société ne se lit pas, l'aperçu le dit et le fichier n'est pas produit.
- Si le statut de travailleur handicapé d'un salarié ne se lit pas, l'aperçu nomme le salarié et le fichier attend.

### DSN : changement de temps de travail
- Quand un forfait jours passe aux heures, ou que la durée change sur la fiche, la DSN déclare les anciennes valeurs au 1er du mois ; l'aperçu le signale.

### Import DSN
- L'import lit le motif de recours des CDD ; une fois à jour, la fiche le porte et la DSN le déclare.

### Bulletins repris
- Un bulletin repris de l'ancien logiciel ne sert plus de référence pour comparer le mois suivant : son net n'est pas comparable et bloquait la validation à tort.

### Validation
- Valider un bulletin pendant qu'il se recalcule ne remet plus l'ancien contenu marqué validé : Martine dit de recharger la page, et rien n'est écrit.
### Impôt des contrats courts
- Un CDD ou une mission de deux mois au plus, sans taux d'impôt reçu, a son abattement d'un demi-Smic sur les deux premiers mois : moins d'impôt prélevé, comme le prévoit le prélèvement à la source.
- Le terme de départ n'étant pas sur la fiche, un CDD court renouvelé au-delà de deux mois garde pour l'instant le calcul sans abattement.

### Prime de partage de la valeur
- Une PPV déjà versée sur un bulletin repris compte désormais pour le plafond annuel et le nombre de primes de l'année.
- Au deuxième versement d'une année, Martine rappelle ce qui a déjà été payé : le montant à saisir est le solde.

### Reçu pour solde de tout compte
- Sans bulletin du mois de sortie, le reçu n'ajoute plus les heures supplémentaires et les primes du mois d'avant, déjà payées.

## paie-2026-11-09.3

### Corrections à la main
- Corriger une cotisation par son montant ne bloque plus la validation du bulletin par une fausse alerte.

### DSN
- La DSN n'envoie plus de numéro de compte à la place de l'identifiant de l'Urssaf ; si l'identifiant manque, l'aperçu le dit et bloque.
- Le versement mobilité part au bordereau Urssaf, avec son taux et sa commune.
- Un taux d'impôt saisi à la main se déclare au barème jusqu'au prochain taux reçu ; l'aperçu le signale.
### Absences
- Congé supplémentaire de naissance : il se saisit sous un congé maternité ou paternité. Le salaire est retenu sans maintien, la DSN le déclare au bon motif et le signalement rappelle le formulaire à déposer.

## paie-2026-11-09.2

### DSN
- Les salariés « extension cadre » de Mont Blanc sont déclarés comme tels en retraite complémentaire, comme dans les DSN du cabinet.

### Barèmes de l'année passée
- Un mois de 2026 régénéré après la pose des barèmes de 2027 pourra se recalculer aux taux de 2026, une fois ceux-ci figés.
### DSN déjà déposée et bulletin changé
- Quand une DSN du mois existe déjà, l'aperçu dit jusqu'à quelle date un « annule et remplace » est possible, et ce qu'il reste à faire après cette date.
- Martine sait produire une DSN « annule et remplace » de tout le mois, seulement sur demande du support et jamais passé la date limite ; le bouton à l'écran reste à faire et aucun fichier ne part seul.
- L'aperçu prévient qu'une régularisation de cotisation part avec les dates du mois en cours, sans son mois d'origine.

## paie-2026-11-09.1

### Sorties et verrou
- Une heure faite en plus une semaine de congés est majorée quand le congé a été posé à l'écran ; une semaine d'arrêt maladie ne la majore pas (sociétés sans compensation entre semaines).
- Rupture, licenciement et préavis comptent depuis la date d'ancienneté de la fiche quand elle précède l'embauche ; le dossier le dit.
- Un bulletin encore en brouillon reste corrigeable après la date du verrou ; seul un bulletin validé se fige.

### Corrections à la main plus sûres
- Correction à la main : le net suit un avantage en nature corrigé, et l'OD porte l'avantage (compte à renseigner par société).
- DSN : une assiette de CSG par nature, plus de base 04 doublée après une correction.
- Une réduction générale corrigée au-delà du cumul est refusée avant d'écrire ; une saisie refusée par le recalcul est listée et se retire.
- Après une correction, Martine dit le mois suivant à recalculer. La carte dit que la réduction générale est reprise le mois suivant.
- Revue : impôt et net relus à la génération ; un écart critique non acquitté bloque la validation.
### Corriger une ligne dit ce qui suit vraiment, et où corriger le reste
- La carte ne promet plus que la DSN et les exports suivent toujours : une DSN déjà déposée ou un export déjà sorti sont à refaire. Sur la réduction générale, elle prévient que l'écart revient le mois suivant.
- Si Martine calcule autre chose après une correction (planning changé, par exemple), la ligne corrigée le dit, et la revue du mois aussi. La correction reste appliquée.
- Les montants hors de la carte (prêts, avances, saisies, indemnités de rupture, indemnités journalières) sont listés avec l'écran où les corriger.

### La DSN refuse un mois repris et une cotisation sans code
- Un mois payé avec l'ancien logiciel ne se déclare plus depuis Martine : l'aperçu l'explique et indique le premier mois à déclarer.
- Une cotisation qui porte un montant sans avoir de code DSN arrête le fichier au lieu d'être oubliée : l'aperçu nomme le salarié et la cotisation, et dit quoi faire.
### La DSN déclare l'activité partielle et le temps partiel thérapeutique
- Les heures chômées et l'indemnité d'activité partielle partent en DSN (motif 602, type 019) et le bulletin imprime les heures et le taux.
- Le temps partiel thérapeutique a son motif (15 à 18 selon l'origine) et la reprise en temps partiel son code 02, au lieu de la maladie. Il se saisit aussi sous accident du travail et maladie professionnelle.
### Le motif de fin de contrat se choisit sur le dossier de sortie
- Le dossier de sortie affiche le motif déclaré en DSN, proposé selon le type de sortie et le contrat. Un motif qui ne va pas avec le contrat est refusé et Martine dit lequel prendre.
- Une fin de CDD avant son terme ne part plus en « fin de CDD » sans qu'on le sache : Martine demande de choisir le motif.

### La date de l'accident se saisit sur l'arrêt
- Les arrêts pour accident ou maladie professionnelle ont un champ « date de l'accident ou de la première constatation », repris par le signalement DSN. Sans date, le signalement le dit avant le dépôt.

### Le mois de sortie va jusqu'au dernier jour du contrat
- Quand un salarié part après l'arrêté des variables, ses heures sup, paniers, absences et congés posés jusqu'à son dernier jour passent sur le bulletin de sortie. Ces jours sont à saisir avant de générer le bulletin.
- Un repos compensateur obligatoire non pris au départ est signalé sur le bulletin, à ajouter à la page Primes, et le reçu pour solde de tout compte indique les heures dues au lieu de « Néant ».

### Un import sur plusieurs mois garde ce que vous corrigez à la relecture
- Quand un fichier couvre plusieurs mois, une case corrigée avant d'enregistrer était perdue : c'était le fichier d'origine qui s'enregistrait. Vos corrections vont maintenant dans le bon mois.

### L'import du calendrier dit quels codes il ne comprend pas
- Un code inconnu (« CHOMAGE PARTIEL », « CP SS », « MODUL »…) devenait un congé sans rien dire. Martine les liste maintenant au moment de l'import, avec le nombre de jours, pour que vous les corrigiez à la relecture.
### Licenciement pour inaptitude et congés de fin de CDD sans compteurs
- Une case « Licenciement pour inaptitude » dit son origine. Si elle est professionnelle, Martine double l'indemnité légale et ajoute une indemnité compensatrice égale au préavis ; la DSN porte le bon motif.
- Quand les compteurs de congés manquent à la fin d'un CDD, le bulletin dit que l'indemnité vient du dixième du contrat et que les congés déjà payés ne sont pas déduits. À vérifier avant de valider.

### Le maintien légal cumule les arrêts des douze derniers mois
- Quand un salarié a déjà été indemnisé sur un autre arrêt dans l'année écoulée, les jours déjà pris sont déduits de ses droits, comme le prévoit le Code du travail. Le maintien ne repart plus à zéro à chaque arrêt.
- Le bulletin dit combien de jours ont été déduits. Les maintiens prévus par la convention ne changent pas.

### La revue d'avant-paie vérifie le minimum annuel de la métallurgie
- À partir d'octobre, chez Cartol et LEWIS, un salarié dont la rémunération de l'année reste sous le minimum de sa classe est signalé, avec le montant qui manque.
- Le contrôle suit la convention : prime d'ancienneté et heures supplémentaires écartées, forfait jours majoré de 30 %. Il ne bloque rien : les primes de fin d'année comptent, à vérifier à la clôture de décembre.

### Une avance sur salaire se retient au dixième du net
- La retenue d'une avance en espèces ne dépasse plus le dixième du net du mois, comme le prévoit le Code du travail. Le reste se retient sur les bulletins suivants, et le bulletin le dit.
- Les acomptes sur un travail en cours ne changent pas : ils restent retenus en entier.

### Martine connaît la convention Syntec
- La grille des salaires minima Syntec est prête, pour les sociétés qui passent sous cette convention.
- Un salarié au forfait jours sous Syntec est signalé si sa position ne l'autorise pas ou si son salaire est sous le plancher de la convention (122 % ou 120 % du minimum). Le bulletin ne change pas : la correction se fait par avenant.

### Une coupure de base n'ouvre plus la garde de reprise
- Si la base ne répond pas au moment du calcul, Martine arrête le bulletin et demande de réessayer. Avant, le mois repris pouvait se recalculer, ou le bulletin partir de cumuls à zéro.
- Le contrôle du taux horaire lit le Smic du mois, et un salarié sans date d'ancienneté n'a plus 26 ans de droits inventés au maintien.

### La revue d'avant-paie rappelle les primes habituelles à saisir
- Une prime versée en août et en septembre par l'ancien logiciel (présence, assiduité, poste…) et que rien ne reporte ce mois-ci est signalée, salarié par salarié.
- Rappel pendant les trois mois qui suivent la reprise, avec un lien vers la saisie. Il ne bloque pas : Martine ne calcule pas ces primes.

### Le titre de séjour est visible sur la fiche en mode paie
- Le badge d'expiration du titre de séjour revient sur la fiche du salarié. L'accueil les comptait déjà dans « Échéances ».
- Rien ne change dans le calcul de la paie.

### Les pièces de la société se déposent sur la page Entreprise
- Nouvel encart « Pièces de la société » dans l'onglet Fiche : Kbis, contrats de mutuelle et de prévoyance, adhésion à la fédération, justificatif JEI, accord sur le temps de travail.
- Martine dit ce qui reste à déposer pour la société et pourquoi. Le dépôt accepte PDF, JPG et PNG, 15 Mo au plus. Rien ne bloque la paie.

### La revue d'avant-paie rappelle les prêts et les saisies à poser
- Si l'ancien logiciel retenait un prêt ou une saisie en septembre et que rien n'est ouvert dans Martine, la revue le dit, salarié par salarié, avec le montant et le lien.
- Rappel pendant les trois mois qui suivent la reprise. Il ne bloque pas : la retenue ne part que si le prêt ou la saisie est posé.

### La liste de contrôle du mois dit ce qui manque encore
- Deux nouvelles lignes sur la page Paie : les taux d'impôt manquants ou périmés, et le compte bancaire de la société.
- Chaque ligne dit quoi faire et où. Un taux absent passait à la grille par défaut sans prévenir sur cette page.

### « Prévu » s'affiche pour tous les salariés au forfait jours
- Le planning d'un forfait est enregistré en heures par jour : l'écran n'affichait « Prévu » que pour la valeur 1, donc jamais.
- Un jour planifié et pas encore confirmé dit maintenant « Prévu », un jour confirmé « Travaillé ». Rien ne change sur les bulletins.

### Le contrat signé se dépose depuis la fiche en mode paie
- Sur la fiche d'un salarié, l'onglet Documents montre maintenant le contrat de travail à côté des bulletins et des attestations.
- Déposez le PDF signé, ou remplacez celui qui est là. Vous n'avez plus besoin de nous l'envoyer.

### Prime d'ancienneté de la métallurgie au forfait jours
- Elle sortait à zéro pour les salariés au forfait jours non cadres : les jours du forfait n'étaient pas comptés.
- Elle suit maintenant la convention (article 142) : valeur du point × taux de la classe × années, majorée de 30 % au forfait jours.
- Là où Quadra applique encore le point de 2025 ou oublie la majoration, Martine suit le texte : l'écart se voit au premier bulletin.

### L'import des DSN ne prend plus la prévoyance pour une mutuelle
- Chaque cotisation est rattachée à son contrat par les liens de la DSN, plus par l'ordre des lignes.
- Contrôlé sur les bulletins de septembre de 5 sociétés : mutuelle présente ou absente à juste titre pour 229 salariés sur 229.

### La part de l'employeur à la mutuelle santé entre toujours dans le net imposable
- La loi la rend imposable (Code général des impôts, article 83). 68 fiches de Cartol, Mont Blanc et Zone 404 l'en sortaient, comme Quadra.
- Le net imposable de ces salariés monte du montant de la part employeur ; l'impôt prélevé suit.
- L'import des DSN lit aussi le forfait jours dans la DSN, et rattache chaque salarié à sa formule de mutuelle même quand les montants varient.

### L'attestation d'emploi suit votre modèle
- Elle reprend votre modèle ligne à ligne : nom et prénom, n° de sécurité sociale, adresse, emploi occupé, reprise d'ancienneté, puis « est employé(e) au sein de notre entreprise depuis le… ». Elle s'appelle désormais « Attestation d'emploi » partout.
- Elle ne parle plus de la naissance, du contrat, du temps de travail ni du salaire : pour le salaire, c'est l'attestation de salaire.
- Si la fiche n'a pas le n° de sécurité sociale ou la date de reprise d'ancienneté, la lettre écrit « Non renseigné sur la fiche salarié » : complétez la fiche, puis générez-la de nouveau.

### Les heures de récupération sont suivies
- Un seul réglage par société (Entreprise > Paie > Organisation du temps) : heures sup payées, ou mises au compteur. Une heure à 25 % donne 1 h 15 de repos, à 50 % 1 h 30.
- Sur le bulletin : heures acquises, heures prises avec leur date, solde. Et sur chaque bulletin, un bouton pour payer les heures du mois au lieu de les mettre au compteur (ou l'inverse), payer le solde, ou revenir en arrière. La conséquence est écrite à côté : une heure mise en repos puis payée perd l'exonération d'impôt et les réductions.
- La récupération se pose comme une absence, à la journée ou en heures. Le solde entre dans la provision des congés. Tant que les soldes de Quadra ne sont pas repris, rien ne change pour personne.

## paie-2026-11-06.1 — 6 novembre 2026

### Le bulletin ne porte plus que ce qu'il doit porter
- « Heures compensées entre semaines (option société) » et « … plus favorable que la règle du 1/10ème » ne s'impriment plus : ces deux phrases restent à l'écran, dans « D'où viennent ces lignes ».
- « Réduction HS structurelles (jours d'absence) » devient « Heures sup. du contrat non faites (absence) » sur les nouveaux bulletins. Le calcul ne change pas.

### L'attestation de salaire maison disparaît, l'arrêt montre son signalement DSN
- Plus de PDF d'attestation pour la CPAM : le signalement d'arrêt en DSN le remplace, et ce document inventait le salaire de la fiche pour les mois sans bulletin.
- À la place, chaque arrêt validé dit où en est son signalement : à déposer avant telle date, en retard, ou fichier généré tel jour. Le dépôt se fait hors de Martine : elle ne le voit pas et ne le prétend pas.

### Plus de montant inventé sans le dire quand un bulletin manque
- Le reçu pour solde de tout compte se refuse sans le bulletin du mois de sortie. L'attestation employeur garde 0 € pour un bulletin sans salaire.
- Des IJ estimées disent combien de mois de référence n'ont pas de bulletin. Une avance sans bulletin dit que sa référence est le brut de la fiche.

### Forfait jours : un jour resté « Prévu » n'est plus une absence
- Dans un mois confirmé en partie, un jour prévu sans réel restait retenu en absence injustifiée. Seul un 0 posé à l'écran dit « non travaillé ».

### Deux messages qui ne demandent rien se taisent
- « Plasturgie : un an d'ancienneté requis… » : le motif se lit sous la ligne d'absence, à l'aperçu et au détail du maintien.
- Le net ne se compare plus à un mois d'entrée incomplet (« +508 % ») : ni orange, ni écart à acquitter avant de valider.

### Provision des congés
- « Mois retenus » s'écrit « 9 mois sur 12 » : Excel n'en fait plus une date.
## paie-2026-11-05.14 — 5 novembre 2026

### Les congés payés utilisent la rémunération de leur période d'acquisition
- Les congés pris, les indemnités de départ et la provision partagent le calcul légal du dixième, comparé au maintien de salaire.
- Les absences assimilées sont reconstituées et les primes exclues retirées, en distinguant les jours ouvrés des jours ouvrables.
- Une rémunération manquante ou une régularisation ambiguë est signalée ; les cumuls repris de l'ancien logiciel sont conservés.


## paie-2026-11-05.13 — 5 novembre 2026

### Les documents de départ n'inventent plus les heures d'un bulletin incomplet
- L'attestation France Travail indique « Non renseigné » si le bulletin repris ne porte pas son temps de travail ; une retenue d'entrée ou de sortie ne devient plus une absence.
- La phrase sur les organismes complémentaires reste lisible quand leur nom manque.
- La mention légale du certificat de travail reste en pied de page, sans créer une deuxième page presque vide.

## paie-2026-11-05.12 — 5 novembre 2026

### Le code PCS d'un collègue d'une autre société n'est plus posé sans l'accord de l'Insee
- Le code d'un collègue de la société reste sûr. Celui d'un collègue d'une autre société ne l'est plus que si l'Insee range ce poste dans ce code.
- Sinon la fiche le propose, avec la raison, sans le remplir ; un métier exact de l'Insee passe devant (« Responsable qualité » en 387d).

### Contribution OETH : le Smic du 31 décembre de l'année due
- Martine lit le Smic au 31 décembre de l'année, comme le demande le guide de l'Urssaf : 11,88 € pour 2025, inchangé, et 12,31 € pour 2026 au lieu de 11,88 €.

## paie-2026-11-05.11 — 5 novembre 2026

### Le dossier de départ d'un CDD estime la prime et les congés selon la loi
- La prime de fin de contrat se calcule sur les salaires de ce contrat seulement, le dernier mois estimé au salaire ; plus aucun mois inventé après le départ.
- Les congés d'un départ déjà payé par l'ancien logiciel se recomptent depuis l'entrée, et le dossier le dit ; un départ en juin ne mélange plus deux périodes de congés sur le bulletin.
- Au choix d'un salarié en CDD, le formulaire de départ propose « Fin de CDD » et la date de fin du contrat ; tout reste modifiable.

## paie-2026-11-05.10 — 5 novembre 2026

### Une attestation pour un salarié, en PDF prêt à signer
- Fiche du salarié > Documents > « Générer une attestation » (aussi en mode paie), ou Exports > Déclarations > « Attestation pour un salarié ».
- Deux lettres : l'attestation de travail (poste, contrat, date d'entrée, ancienneté du bulletin, temps de travail, rémunération, période d'essai en cours) et l'attestation de salaire (brut et net avant impôt des derniers bulletins remis, 3 mois par défaut, jusqu'à 12).
- Une information absente de la fiche laisse des pointillés à remplir à la main. Martine refuse ce qu'elle ne peut pas attester, et le dit : un contrat fini (c'est le certificat de travail), un salaire sans bulletin validé et remis.

### « Attestations & annexes » devient « Récapitulatif des salaires du mois »
- Ce tableau n'a jamais été une attestation : il porte maintenant son vrai nom.
- La colonne « Matricule » donne le vrai matricule du salarié ; les colonnes « Type attestation » et « Statut » disparaissent.
- Les attestations de salaire pour la CPAM et France Travail partent toujours dans la DSN.

## paie-2026-11-05.9 — 5 novembre 2026

### Un arrêt maladie ordinaire acquiert 2 jours de congés par mois
- Depuis la loi du 22 avril 2024, un mois d'arrêt maladie ordinaire donne 2 jours ouvrables de congés, contre 2,5 pour un mois travaillé ; Martine comptait 2,5.
- Un accident du travail, une maladie professionnelle, une maternité ou une paternité gardent 2,5 jours ; les arrêts d'avant la reprise des soldes ne changent rien.
- En métallurgie, la convention (article 84) compte l'arrêt comme du travail, de 2 à 8 mois selon l'ancienneté : les compteurs de LEWIS et de Cartol ne bougent pas.

## paie-2026-11-05.8 — 5 novembre 2026

### Martine trouve le code PCS-ESE
- Sur la fiche et à la création, le code se choisit dans la liste officielle des 430 codes, en cherchant un code, un intitulé ou un métier (« soudeur »).
- Quand des collègues au même poste ont tous le même code, Martine le remplit et dit pourquoi ; sinon elle propose trois codes. Vous pouvez toujours le changer.
- Quand un code change, la DSN suivante déclare l'ancien code, comme le demande l'Urssaf ; un nouvel import de DSN ne remet plus « 9999 » sur un code trouvé.

## paie-2026-11-05.6 — 5 novembre 2026

### La provision des congés suit la règle légale
- Chaque période de congés vaut le plus élevé du maintien de salaire et du dixième, comme au départ d'un salarié : un mois d'absence ne fait plus baisser la valeur des jours.
- Dans le dixième, le salaire des absences est reconstitué : en entier pour un accident du travail, une maternité ou une paternité, à 80 % pour un arrêt maladie.
- Le maintien compte le salaire du contrat et les primes versées chaque mois ; de nouvelles colonnes montrent la valeur du jour, les bases du dixième et la méthode retenue.

## paie-2026-11-05.4 — 5 novembre 2026 (et .3)

### Un salarié peut être dispensé de mutuelle
- Modifier la fiche > Paie sociale, sans formule choisie : « Le salarié ne veut pas adhérer (dispense) », un motif parmi les cas de la loi, et la date de sa demande signée.
- Avec une dispense valable, l'aperçu de la DSN ne dit plus « mutuelle absente » ; sans formule ni dispense, il dit où aller et quoi faire.
- Pour un salarié couvert par la mutuelle de son conjoint ou d'un autre employeur, le justificatif se redemande chaque année : la DSN le rappelle au bout d'un an.

## paie-2026-11-05.2 — 5 novembre 2026

### Le repos compensateur entre dans la provision des congés
- L'état de provision a une colonne « Solde jrs repos compensateur », comptée dans le total des jours.
- Les heures de repos acquises et pas encore prises sont converties en jours (7 h par jour, ou le réglage de la société) et valorisées au même prix que les congés.
- Un repos pris sans crédit ne diminue pas la provision : la colonne « Anomalie » le signale.

## paie-2026-11-05.1 — 5 novembre 2026

### Le code PCS-ESE « 9999 » est accepté
- « 9999 » veut dire « profession inconnue » : c'est un code officiel de la DSN.
- La fiche d'un salarié qui a ce code peut de nouveau être enregistrée, et l'aperçu DSN ne le dit plus faux.
- Les salariés repris de Quadra avec ce code gardent un vrai code à trouver.

## paie-2026-11-04.7 — 4 novembre 2026

### Les prêts et les avances ne se perdent plus en silence
- Si une retenue de prêt ou d'avance ne s'enregistre pas, le bulletin le dit par une alerte.
- Une avance ne peut plus être retenue deux fois au recalcul.
- Un taux ou un barème illisible arrête le calcul au lieu de prendre une valeur par défaut.

### Plus rapide, sans rien changer aux montants
- Les barèmes ne sont plus relus en entier à chaque bulletin : seulement quand l'un d'eux a changé.
- Trois index accélèrent l'import DSN, les absences et l'import des pointages.
- Des appels à des tables qui n'existent pas sont retirés.

### La connexion dit pourquoi elle échoue
- Compte sans accès actif, trop de tentatives, service indisponible : chaque cas a son message.
- Un mot de passe faux et un compte inconnu gardent le même message, pour ne pas dire qu'un compte existe.
- Rien ne change pour une connexion qui réussit.

## paie-2026-11-04.6 — 4 novembre 2026

### L'aperçu d'un signalement DSN avant envoi
- Chaque signalement d'arrêt, de reprise ou de fin de contrat a un bouton « Aperçu ».
- La fenêtre montre le fichier en clair, rubrique par rubrique, avec ce que veut dire chaque code (« 01 = maladie »), et le fichier brut.
- L'aperçu n'envoie et n'enregistre rien ; le numéro de sécurité sociale y est masqué.

## paie-2026-11-04.5 — 4 novembre 2026

### Un cadre a toujours sa prévoyance
- Un cadre sans prévoyance n'a plus de bulletin : le message dit de cocher « Adhésion prévoyance » sur sa fiche et de choisir le contrat.
- Un bandeau le signale aussi sur la fiche.
- En plasturgie, même règle pour un non-cadre qui a atteint 3 mois d'ancienneté.

### Des calculs repris de l'audit de paie
- Un net imposable négatif ne donne plus d'impôt prélevé ; en DSN, l'assiette et le prélèvement ne sont plus jamais négatifs.
- La participation et l'intéressement sortent de la part saisissable du salaire.
- L'indemnité de fin de CDD se calcule sur toute la rémunération du contrat, renouvellements compris.

### Métallurgie
- La prime d'ancienneté suit la valeur du point 2026 de chaque territoire, à sa date.
- L'indemnité de licenciement ou de rupture conventionnelle ne descend plus sous le plancher de la convention.
- Rien ne change pour les autres conventions.

### Une erreur ne passe plus en silence
- Une action qui échoue le dit toujours ; trois messages peuvent s'afficher à la fois.
- Les boutons inactifs disent pourquoi, et la connexion dit pourquoi elle échoue.
- Le suivi IJSS, la badgeuse et l'import des taux d'impôt disent leurs erreurs.

### La paie du mois d'abord
- La page Paie s'ouvre sur la vue « Par mois ».
- Le mode groupé ne demande qu'une confirmation, qui nomme les calendriers incomplets.
- La DSN n'est cochée « faite » qu'une fois marquée déposée.

### Plus rapide au démarrage
- Le premier chargement du site passe d'environ 2,3 Mo à 0,9 Mo.
- La barre latérale ne relit plus tous ses compteurs à chaque écran.
- Sans logo de société, c'est le « M » de Martine qui s'affiche.

## paie-2026-11-04.4 — 4 novembre 2026

### Moins de code inutile
- Rien ne change à l'écran ni dans les bulletins.
- 36 fichiers et 101 fonctions qui ne servaient plus sont retirés, avec 19 bibliothèques.
- Moins de code à vérifier, et trois failles connues de bibliothèques disparaissent avec elles.

### La base de paie fermée aux accès directs
- Rien ne change à l'écran ni dans les bulletins.
- Les tables de la paie ne s'ouvrent plus qu'au serveur de Martine, plus à un accès public.
- Une fonction qui permettait d'exécuter n'importe quelle requête est supprimée.

## paie-2026-11-04.3 — 4 novembre 2026

### « Groupe C » ne s'invente plus
- La classification d'un salarié n'est plus remplie d'office, ni à la création ni à la modification de la fiche.
- Sous une convention à coefficient seul (plasturgie), la fiche affiche « Coeff. 700 », sans groupe ni classe.
- Sous une convention, la création demande de choisir la classification.

### Le même mois sur tous les écrans
- Calendrier, Primes, Paie et export s'ouvrent sur le même mois de paie, écrit dans l'adresse.
- Du 1er au 15 du mois, c'est le mois précédent : celui qu'on paie.
- Le mois choisi suit d'un écran à l'autre.

### Le forfait jours réduit
- La fiche d'un salarié au forfait jours accepte son propre nombre de jours (par exemple 43 pour un jour par semaine).
- La réduction générale se calcule sur ce forfait, et non plus sur celui de la société.
- Sans valeur sur la fiche, rien ne change.

### Un compte par prêt
- Un prêt peut porter son propre compte comptable, saisi à sa création.
- L'écriture de paie crédite ce compte de chaque remboursement.
- Sans compte, le prêt suit le compte « prêt » de la société, comme avant.

## paie-2026-11-04.2 — 4 novembre 2026

### Le montant net social de 2026
- Le « Montant net social » des bulletins ne compte plus les parts de l'employeur pour la mutuelle et la prévoyance.
- En 2026, la règle les exclut ; elles n'entreront que pour les salaires de 2027, si le décret paraît.
- Le brut, les cotisations, le net imposable et le net à payer ne changent pas.

### Le jour où le salarié voit son bulletin
- La fenêtre « Valider les bulletins prêts » dit le vrai jour où les salariés verront leurs bulletins.
- Une paie validée après ce jour (octobre validé en novembre, par exemple) est visible et figée dès la validation : la fenêtre le dit.
- Un bulletin de sortie est visible dès sa validation : la fenêtre le nomme.

### Pas de certificat pour la DSN
- La carte Net-entreprises ne propose plus « API — certificat » : il n'y a pas de certificat à demander.
- Elle ne demande plus de mot de passe et ne propose plus de « tester la connexion » : l'envoi direct n'est pas encore branché.
- La DSN se dépose à la main sur net-entreprises.fr, comme avant.

### Les chargements disent ce qui se passe
- Le requin disparaît : chaque chargement montre une barre fine et ce qui charge, en mots.
- La génération de la paie et l'écran de démarrage gardent leur compteur et leurs textes, sans requin.
- L'onglet du navigateur et l'aperçu des liens montrent le « M » de Martine.

## paie-2026-11-04.1 — 4 novembre 2026

Déployée depuis la branche `deploy/c1-2026-11-04` (import des pointages : case « absent », tableur de LEWIS, badges dans la revue). Entrée non rédigée au moment du déploiement.

## paie-2026-11-03.1 — 3 novembre 2026

### Des textes qui disent vrai
- La pastille orange en haut à droite dit « Données réelles · envois limités » au lieu de « Environnement de test ».
- En la survolant : vos données sont réelles et conservées, et ce qui ne part pas encore (e-mails des salariés, DSN, signature, comptable).
- Les e-mails automatiques arrivent de la part de « Martine ».

### Version visible
- La version du site s'affiche en bas du menu, par exemple « Version paie-2026-11-03.1 ».
- En signalant un écart, la donner au support : on saura quel code a calculé le bulletin.
- Le site ne peut plus être mis à jour si les vérifications automatiques ne sont pas vertes.

### Documents internes à l'abri
- Rien ne change à l'écran ni dans les bulletins.
- Les fichiers de travail tirés des bulletins et les documents commerciaux ne peuvent plus partir sur le dépôt public.
- Une protection supplémentaire de la base de paie est prête ; elle ne s'appliquera qu'après accord.

### Vérifications automatiques étanches
- Rien ne change à l'écran ni dans les bulletins.
- Les vérifications automatiques du code ne peuvent plus écrire dans la base où se fait la paie.
- Elles reprennent quelques minutes au lieu de vingt, donc les corrections arrivent plus vite.
