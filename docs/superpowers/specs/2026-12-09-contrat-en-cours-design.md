# Contrat en cours : prolonger un CDD, le passer en CDI

Retour du 09/12/2026 : la carte « Contrats » de la fiche ne propose que l'ajout d'un
contrat passé. La RH veut, au même endroit, prolonger le CDD, en faire un autre contrat
ou le corriger. Aujourd'hui, prolonger passe par « Modifier la fiche », sans trace ni
contrôle ; « Nouveau contrat » n'apparaît qu'après un départ.

## Sources (ouvertes le 09/12/2026)

- service-public F38 (renouvellement) : 2 renouvellements au plus, sauf convention ou
  accord de branche ; clause du contrat ou avenant proposé avant le terme ; un CDD sans
  terme précis ne se renouvelle pas ; durée totale 18 mois dans le cas général, 24 mois
  en attente de la suppression d'un poste, fin de saison pour un saisonnier.
- service-public F40 (fin de CDD) : pas de prime de précarité en cas d'embauche en CDI à
  l'issue du CDD, renouvelé ou non ; la relation qui continue après le terme sans
  renouvellement devient un CDI, ancienneté gardée (L1243-11).
- Cahier technique DSN 2026.1 : la date de fin prévisionnelle (S21.G00.40.010) porte la
  nouvelle date dans la DSN du mois ; un changement de nature se déclare dans le bloc
  « Changements contrat » (S21.G00.41.004, ancienne nature), avec la profondeur de
  recalcul (S21.G00.41.028) au premier du mois.

## Écran

La carte part de la décision à prendre, pas de la saisie.

- CDD : une ligne (type, début, fin), un lien « Corriger » (ouvre la fiche) et trois
  boutons : « Prolonger le CDD », « Passer en CDI », « Préparer la sortie » (le départ,
  motif fin de CDD, date de fin préremplie).
- À 30 jours de la fin : pastille « Fin dans N jours » et la question « Que se passe-t-il
  le JJ/MM/AAAA ? ». Fin dépassée sans départ : la carte passe en rouge et dit la règle
  (L1243-11).
- CDI : la ligne et « Corriger », rien d'autre.
- Historique du contrat (début, renouvellements, passage en CDI), seulement s'il y a un
  événement.
- « Nouveau contrat » reste réservé au salarié parti : en poste, enchaîner sans coupure,
  c'est prolonger ou passer en CDI.
- Contrats passés : la liste, et l'ajout replié sous un lien.

Fenêtre « Prolonger » : nouvelle date de fin, date de l'avenant (aujourd'hui par
défaut), récapitulatif calculé à la saisie (rang du renouvellement sur 2, durée totale
sur le plafond du motif, avenant avant la fin). Fenêtre « Passer en CDI » : une date (le
lendemain de la fin par défaut) et ce que fait Martine.

## Règles

Les avertissements ne bloquent jamais. Se refusent seulement : un contrat qui n'est pas
un CDD, un CDD sans date de fin (prolonger), une nouvelle fin qui n'est pas après
l'actuelle (c'est une correction), un CDI qui commencerait avant le CDD, un salarié en
sortie ou parti.

Avertissements : 3e renouvellement ou plus ; durée totale au-delà du plafond du motif
(18 mois, 24 pour le motif 13, aucun pour 03 et 06) ; avenant daté après la fin (le
contrat est devenu un CDI) ; CDI qui commence plus d'un jour après la fin du CDD.

## Données

Pas de table ni de migration.

- `specificites_paie.historique_contrat` : la liste des événements du contrat
  (`renouvellement` : rang, date de l'avenant, ancienne et nouvelle fin ;
  `passage_cdi` : date d'effet, ancien type, ancienne fin). Aucun bulletin ne la lit :
  elle est hors de l'empreinte. « Nouveau contrat » la retire de la fiche ; la fiche
  rangée la garde.
- Renouvellement fait avant Martine (ou hors du bouton) : la fin déclarée par l'ancienne
  DSN (`dsn_reprise.date_fin_contrat`) est plus tôt que la première fin connue du CDD
  (celle de la fiche, ou l'ancienne fin du premier événement noté), et pas avant son
  début : un renouvellement est compté et montré « fait avant Martine », sans date. Il
  s'écrit dans l'historique au premier geste (prolonger, passer en CDI) : noté, il
  n'est plus déduit. Seul le dernier renouvellement d'avant se voit.
- `classification_conventionnelle.nature_changement` : la note DSN, posée par le
  serveur dans `update_employee` à chaque changement de nature (le geste « Passer en
  CDI » ou « Corriger »), comme `temps_travail_changement`. Elle garde l'ancienne
  nature, l'ancienne fin prévue et l'ancien motif de recours : un mois d'avant le
  changement se déclare avec eux. « Nouveau contrat » la retire.
- DSN d'un CDI : ni date de fin prévisionnelle ni motif de recours.

## Paie

Un renouvellement reste le même contrat : la prime de précarité se calcule à la vraie
fin, sur tout le contrat (déjà le cas) ; un passage en CDI n'en paie pas (le moteur ne
la calcule que pour un CDD). Rien de neuf dans le moteur.

## Tests

Règles pures (Python et TypeScript, mêmes cas), note DSN et bloc 41, contrat du mois
avant le changement, passage du 1er janvier et du 1er juin, écran (états de la carte,
fenêtres). Écriture jouée pour de vrai sur une société de test après la mise en ligne.
