/** Aide commune à la fiche salarié et au tiroir de la page Calendrier. */
export function CalendarEntryHelp() {
  return (
    <details className="mx-2 mb-3 rounded-md border bg-muted/20 px-3 py-2 text-sm">
      <summary className="cursor-pointer font-medium">Quel type choisir pour un jour à 0 h ?</summary>
      <div className="mt-2 space-y-2 text-xs text-muted-foreground">
        <p>
          <strong>Récupération des heures du compteur Martine :</strong> dans la case du jour,
          {' '}« Récupération (compteur)… », ou le bouton « Poser une récupération » ; dans la vue
          {' '}Planning, « Récup. (compteur) » à la saisie du jour. Les heures sortent du compteur
          et le salaire du jour est maintenu. Ces choix n’existent que si la société tient un
          compteur de récupération, et restent grisés tant que le calendrier n’est pas enregistré.
        </p>
        <p>
          <strong>Heures de récupération suivies dans l’ancien logiciel :</strong> saisissez leur solde
          {' '}en « Solde initial » du compteur, puis posez « Récupération (compteur)… » sur le jour,
          {' '}comme une récupération Martine.
        </p>
        <p>
          <strong>Compensation faite à l’extérieur :</strong> vérifiez que l’option
          {' '}« Compensation des heures entre semaines » est désactivée dans Mon Entreprise → Paie
          pour éviter de compenser deux fois.
          Vérifiez aussi le routage vers le compte d’heures, le choix individuel du mois
          et les mouvements CET déjà validés.
        </p>
        <p>
          <strong>Temps partiel :</strong> les heures au-delà du contrat sont des heures
          complémentaires. N’utilisez pas la déclaration d’heures supplémentaires à 25 % / 50 %
          pour les remplacer. Leur déclaration se fait dans l’onglet « Corriger » du bulletin :
          {' '}« Ajouter une ligne » → « Des heures » → « Ce mois-ci », aux paliers affichés.
        </p>
        <p>
          <strong>Autre absence :</strong> choisissez son motif réel (congés payés, RTT,
          arrêt ou absence non rémunérée). Un zéro importé ne donne pas le motif :
          faites-le confirmer avant de choisir.
        </p>
        <p>
          <strong>Travail prévu avec réel à 0 h :</strong> le calendrier reste à vérifier.
          Ne recopiez pas le prévu dans le réel pour masquer cette alerte.
        </p>
      </div>
    </details>
  );
}
