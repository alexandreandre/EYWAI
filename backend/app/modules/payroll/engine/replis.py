"""Replis signalés : un calcul qui n'a pas pu se faire doit se voir sur le bulletin.

Quand une lecture échoue pendant la génération (réglages du maintien de
salaire, avances à rembourser, dossier de sortie), le moteur continue et
produit un bulletin plausible. Jusqu'ici, la seule trace était un log, parfois
rien. Chaque repli ajoute désormais une alerte au bulletin, dans la liste
`alertes_baremes` que les RH voient à la génération.

Première étape, volontairement non bloquante : l'alerte se voit, la
génération n'est pas empêchée. Le blocage viendra une fois vérifié qu'aucun de
ces replis ne se produit en temps normal (audit du 25/09/2026, constats B3 à
B6 ; plan, axe 5).

Les calculs qui n'ont pas le contexte de paie sous la main (chargeurs de
règles, lectures de bulletins passés, pied de page) notent leur repli avec
`noter_repli(code)` : le générateur ouvre une collecte pour la durée d'une
génération et reporte ce qui a été noté dans les alertes du bulletin. Hors
génération (écrans, simulations, scripts), `noter_repli` ne fait rien de plus
que le log déjà écrit par l'appelant.

La mutuelle n'est pas un repli : un bulletin ne sort jamais sans elle, sa
lecture impossible arrête le calcul (engine/mutuelles.py, 29/09/2026).
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from typing import Any, Dict, List, Optional

CODE_REPLI_MAINTIEN = "repli_maintien_salaire"
CODE_REPLI_AVANCES = "repli_avances"
CODE_REPLI_SORTIE = "repli_indemnites_sortie"
CODE_REPLI_CONVENTION = "repli_convention_collective"
CODE_REPLI_EVOLUTION_SALAIRE = "repli_evolution_salaire"
CODE_REPLI_MODULATION = "repli_modulation"
CODE_REPLI_PRIMES_POSTES = "repli_primes_postes"
CODE_REPLI_CONGES_FIN_CONTRAT = "repli_conges_fin_contrat"
CODE_REPLI_DIXIEME_CONTRAT = "repli_dixieme_contrat"
CODE_REPLI_PRORATA_ANCIENNETE = "repli_prorata_prime_anciennete"
CODE_REPLI_FORFAIT_ANCIENNETE = "repli_forfait_conges_anciennete"
CODE_REPLI_REFERENCE_CONGES = "repli_reference_conges"
CODE_REPLI_SOLDES_CONGES = "repli_soldes_conges"
CODE_REPLI_VARIABLES_AUTO = "repli_variables_auto"
CODE_REPLI_REGLAGES_CONGES = "repli_reglages_conges"
CODE_REPLI_ARRETS_ILLISIBLES = "repli_arrets_illisibles"
CODE_REPLI_REPRISE_EFFECTIVE = "repli_reprise_effective"
CODE_REPLI_PRETS = "repli_prets"
CODE_REPLI_AVANTAGE_PRET = "repli_avantage_pret"
CODE_REPLI_RETENUES_A_RECALCULER = "repli_retenues_a_recalculer"
CODE_REPLI_RESTE_DU = "repli_reste_du_non_mis_a_jour"
CODE_REPLI_TAUX_MAINTIEN = "repli_taux_horaire_maintien"
CODE_REPLI_REPOS_COMPENSATEUR = "repli_repos_compensateur"
CODE_REPLI_HS_MAINTIEN = "repli_heures_structurelles_maintien"
CODE_REPLI_BRUTS_IJSS = "repli_bruts_reference_ijss"
CODE_REPLI_CONGES_PLANNING = "repli_conges_du_planning"

#: Repli de fin de CDD sans compteurs (R-249) : dit sur le bulletin, à la
#: génération et au dossier de départ.
MESSAGE_DIXIEME_CONTRAT_NON_DEDUIT = (
    "Indemnité de congés calculée au dixième de toute la rémunération du contrat, faute de "
    "compteurs de congés : les congés déjà indemnisés pendant le contrat ne sont pas déduits. "
    "À vérifier avant de valider ce bulletin."
)

_MESSAGES: Dict[str, str] = {
    CODE_REPLI_DIXIEME_CONTRAT: MESSAGE_DIXIEME_CONTRAT_NON_DEDUIT,
    CODE_REPLI_MAINTIEN: (
        "Maintien de salaire non calculé : une erreur a empêché le calcul. "
        "L'arrêt est retiré sans maintien ni indemnités journalières. "
        "À vérifier avant de valider ce bulletin."
    ),
    CODE_REPLI_AVANCES: (
        "Remboursements d'avances non calculés : une erreur a empêché le calcul. "
        "Aucune avance n'est retenue sur ce bulletin. "
        "À vérifier avant de le valider."
    ),
    CODE_REPLI_SORTIE: (
        "Dossier de sortie non lu : une erreur a empêché sa lecture. "
        "Le bulletin est calculé comme un mois ordinaire, sans indemnités de sortie. "
        "À vérifier avant de le valider."
    ),
    CODE_REPLI_CONVENTION: (
        "Règles de la convention collective lues en partie seulement : prime "
        "d'ancienneté, minima ou heures supplémentaires conventionnelles peuvent "
        "manquer. À vérifier avant de valider ce bulletin."
    ),
    CODE_REPLI_EVOLUTION_SALAIRE: (
        "Évolution de salaire non lue : le salaire de base de la fiche est utilisé, "
        "sans prorata de changement de salaire ni rappel. "
        "À vérifier avant de valider ce bulletin."
    ),
    CODE_REPLI_MODULATION: (
        "Durées hebdomadaires de modulation non lues : les heures supplémentaires "
        "sont calculées sur la durée du contrat. "
        "À vérifier avant de valider ce bulletin."
    ),
    CODE_REPLI_PRIMES_POSTES: (
        "Primes de poste non recalculées sur la fenêtre des variables : le résumé "
        "enregistré avec le planning est repris, ou rien s'il manque. "
        "À vérifier avant de valider ce bulletin."
    ),
    CODE_REPLI_CONGES_FIN_CONTRAT: (
        "Indemnité de congés de fin de contrat calculée sans toutes ses données : "
        "compteurs de congés ou rémunération de la période précédente illisibles. "
        "À vérifier avant de valider ce bulletin."
    ),
    CODE_REPLI_PRORATA_ANCIENNETE: (
        "Jours de maintien non calculés : la prime d'ancienneté n'est pas "
        "proratisée sur l'arrêt. À vérifier avant de valider ce bulletin."
    ),
    CODE_REPLI_FORFAIT_ANCIENNETE: (
        "Congés d'ancienneté non lus : le forfait annuel en jours n'en est pas "
        "réduit. À vérifier avant de valider ce bulletin."
    ),
    CODE_REPLI_REFERENCE_CONGES: (
        "Bulletins de la période de référence des congés lus en partie seulement : "
        "l'indemnité de congés au dixième peut être sous-évaluée. "
        "À vérifier avant de valider ce bulletin."
    ),
    CODE_REPLI_SOLDES_CONGES: (
        "Soldes de congés non calculés : le pied du bulletin ne les affiche pas. "
        "À vérifier avant de valider ce bulletin."
    ),
    CODE_REPLI_VARIABLES_AUTO: (
        "Variables de paie automatiques non générées : primes et astreintes issues "
        "du planning peuvent manquer. À vérifier avant de valider ce bulletin."
    ),
    CODE_REPLI_REGLAGES_CONGES: (
        "Réglages de congés de la société non lus : la période de référence est "
        "supposée commencer en juin. À vérifier avant de valider ce bulletin."
    ),
    CODE_REPLI_ARRETS_ILLISIBLES: (
        "Arrêts de travail non lus : une prolongation a pu être calculée comme un nouvel "
        "arrêt (carence, maintien et indemnités journalières faux), et des heures saisies "
        "un week-end, un repos ou un férié pendant un arrêt ont pu compter comme heures "
        "travaillées. À vérifier avant de valider ce bulletin."
    ),
    # Seulement pour une convention qui applique la reprise effective, et quand
    # elle aurait joué (`paliers_convention`, `reprise_non_lue_depuis`).
    CODE_REPLI_REPRISE_EFFECTIVE: (
        "Bulletins passés illisibles ou non lus : la règle de la reprise effective du "
        "travail entre deux arrêts (métallurgie, art. 91.1.3) n'a pas pu être appliquée, et "
        "un crédit neuf de maintien a peut-être été ouvert à tort. "
        "À vérifier avant de valider ce bulletin."
    ),
    CODE_REPLI_TAUX_MAINTIEN: (
        "Maintien de salaire calculé sans taux horaire lisible : compté en jours ouvrés, "
        "il ressort à 0 €. À vérifier avant de valider ce bulletin."
    ),
    CODE_REPLI_REPOS_COMPENSATEUR: (
        "Compteur de repos compensateur non recalculé après ce bulletin : le solde affiché "
        "peut être en retard d'un mois. Le prochain bulletin ou une nouvelle génération le "
        "remet à jour. À vérifier avant de valider ce bulletin."
    ),
    CODE_REPLI_HS_MAINTIEN: (
        "Heures supplémentaires structurelles non lues pour le maintien : une journée "
        "maintenue ne restitue que la base de 35 h. À vérifier avant de valider ce bulletin."
    ),
    CODE_REPLI_BRUTS_IJSS: (
        "Salaires de référence des indemnités journalières non lus : elles sont "
        "estimées sur le salaire de base, sans les primes ni les heures des mois "
        "d'avant l'arrêt. À vérifier avant de valider ce bulletin."
    ),
    CODE_REPLI_CONGES_PLANNING: (
        "Congés payés posés au planning non lus : les soldes sont calculés sur les "
        "seules demandes validées et peuvent être trop hauts. "
        "À vérifier avant de valider ce bulletin."
    ),
    CODE_REPLI_PRETS: (
        "Remboursements de prêts non calculés : une erreur a empêché le calcul. "
        "Aucune échéance de prêt n'est retenue sur ce bulletin. "
        "À vérifier avant de le valider."
    ),
    CODE_REPLI_AVANTAGE_PRET: (
        "Avantage en nature du prêt non calculé : une erreur a empêché le calcul. "
        "Le brut ne compte pas l'avantage des intérêts du prêt de l'employeur. "
        "À vérifier avant de valider ce bulletin."
    ),
    # L'enregistrement s'arrête au premier échec, avant de toucher au reste dû :
    # le recalcul refait la même retenue, une seule fois.
    CODE_REPLI_RETENUES_A_RECALCULER: (
        "Retenues du bulletin mal enregistrées : une saisie, une avance ou un prêt "
        "retenu sur ce bulletin n'a pas été enregistré en entier (historique, "
        "bulletin ou PDF). Recalculer le bulletin le refait. "
        "À vérifier avant de le valider."
    ),
    # La retenue est enregistrée, mais pas le reste dû : le recalcul ne le
    # rattrape pas (il défait puis refait d'après la retenue enregistrée).
    CODE_REPLI_RESTE_DU: (
        "Reste dû non mis à jour : la retenue de ce bulletin est juste, mais le "
        "reste dû de l'avance ou du prêt (capital restant, échéancier) n'a pas "
        "suivi, et recalculer ne le rattrape pas. À vérifier avant de calculer "
        "le mois suivant : sans correction, sa retenue serait fausse."
    ),
}

# Alertes de repli de la génération en cours (voir `ouvrir_collecte`).
_COLLECTE: ContextVar[Optional[List[Dict[str, Any]]]] = ContextVar(
    "replis_de_la_generation", default=None
)


def alerte_de_repli(code: str) -> Dict[str, Any]:
    """L'alerte d'un repli, au format des autres alertes du bulletin."""
    return {"code": code, "message": _MESSAGES[code], "repli": True}


def _ajouter(alertes: List[Dict[str, Any]], code: str) -> None:
    if any(isinstance(a, dict) and a.get("code") == code for a in alertes):
        return
    alertes.append(alerte_de_repli(code))


def signaler_repli(contexte: Any, code: str) -> None:
    """Ajoute l'alerte au contexte de paie (reprise dans le bulletin final)."""
    alertes = getattr(contexte, "alertes_baremes", None)
    if not isinstance(alertes, list):
        alertes = []
        contexte.alertes_baremes = alertes
    _ajouter(alertes, code)


def ajouter_repli(alertes: List[Dict[str, Any]], code: str) -> None:
    """Ajoute l'alerte à une liste d'alertes déjà constituée."""
    _ajouter(alertes, code)


def ouvrir_collecte(alertes: List[Dict[str, Any]]) -> Token:
    """Pour la durée d'une génération : les replis notés vont dans `alertes`.

    Rendre le jeton à `fermer_collecte`, dans un `finally`.
    """
    return _COLLECTE.set(alertes)


def fermer_collecte(jeton: Token) -> None:
    _COLLECTE.reset(jeton)


def noter_repli(code: str) -> None:
    """Note un repli pour la génération en cours ; sans génération, ne fait rien."""
    alertes = _COLLECTE.get()
    if alertes is not None:
        _ajouter(alertes, code)


def noter_alerte(code: str, message: str) -> None:
    """Note une alerte non bloquante (pas un repli : le calcul s'est fait, la
    RH doit vérifier) pour la génération en cours ; sans génération, rien."""
    alertes = _COLLECTE.get()
    if alertes is None or any(isinstance(a, dict) and a.get("code") == code for a in alertes):
        return
    alertes.append({"code": code, "message": message, "critique": False, "severity": "warning"})


def avec_repli(donnees: Dict[str, Any], code: str) -> Dict[str, Any]:
    """Le bulletin, avec l'alerte du repli en plus (copie, le bulletin reçu ne change pas)."""
    donnees = dict(donnees)
    donnees["alertes_baremes"] = fusionner_replis(
        donnees.get("alertes_baremes"), [alerte_de_repli(code)]
    )
    return donnees


def fusionner_replis(
    alertes_du_bulletin: List[Any] | None, replis: List[Dict[str, Any]]
) -> List[Any]:
    """Les alertes du bulletin, plus les replis (et alertes notées, `noter_alerte`)
    qui n'y sont pas déjà."""
    fusion = list(alertes_du_bulletin or [])
    for repli in replis:
        code = repli["code"]
        if code in _MESSAGES:
            _ajouter(fusion, code)
        elif not any(isinstance(a, dict) and a.get("code") == code for a in fusion):
            fusion.append(dict(repli))
    return fusion
