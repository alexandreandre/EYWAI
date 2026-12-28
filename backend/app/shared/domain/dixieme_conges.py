"""Base du dixième des congés : domaine pur commun aux bulletins et exports.

Sources ouvertes le 05/11/2026 :
https://code.travail.gouv.fr/code-du-travail/l3141-24
https://www.service-public.gouv.fr/particuliers/vosdroits/F33359
https://www.service-public.gouv.fr/particuliers/vosdroits/F37482

Les codes des lignes sont fournis par l'adaptateur (inventaire du moteur).
Les libellés restent nécessaires aux bulletins repris, sans code Martine.
Ce module ne charge ni le moteur, ni la base, et ne modifie aucune entrée.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

#: Libellé normalisé de la ligne « Régularisation de congés payés » (CP-MAINT).
_REGULARISATION_DE_CONGES = "regularisation de conges payes"

#: Le salaire de la période d'acquisition manque : aucun dixième à comparer.
DIXIEME_NON_COMPARE = (
    "Dixième non comparé, congés payés au maintien : salaires de la période d'acquisition incomplets."
)


def texte_normalise(valeur: Any) -> str:
    texte = unicodedata.normalize("NFKD", str(valeur or "")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", texte.lower())).strip()


def est_libelle_absence(libelle: Any) -> bool:
    return texte_normalise(libelle).startswith((
        "absence", "h absence", "jours absence", "abs ",
    ))


def _montant(ligne: Mapping[str, Any], cle: str) -> float:
    try:
        return float(ligne.get(cle) or 0.0)
    except (TypeError, ValueError):
        return 0.0


def part_reconstituee(libelle: Any) -> float:
    """L3141-24 I : maladie ordinaire 80 %, AT/MP et parentalité 100 %, congé
    supplémentaire de naissance 0 %.

    Le temps partiel thérapeutique n'est pas une suspension pour arrêt : pas
    de salaire fictif à 80 % (Service public F144, rémunération du travail
    accompli). L'accident de trajet est assimilé à l'AT pour les congés
    (CDTN, fiche ministérielle arrêt AT/MP, Cass. soc. 03/07/2012).
    L'activité partielle compte au salaire normal (F33359, R5122-11).
    """
    texte = texte_normalise(libelle)
    if "therapeutique" in texte:
        return 0.0
    # Le congé supplémentaire de naissance n'est pas une période de travail
    # effectif pour les congés (L3141-5 ne le cite pas ; L1225-46-3 ne
    # l'assimile que pour l'ancienneté) : aucun salaire reconstitué.
    if "naissance" in texte and "supplementaire" in texte:
        return 0.0
    if "non professionnel" in texte or "non professionnelle" in texte:
        return 0.8
    if texte in {"at", "a t", "at mp"} or re.search(r"\b(?:absence|arret) (?:at|a t)\b", texte):
        return 1.0
    if any(mot in texte for mot in (
        "accident travail", "accident du travail", "accident trajet", "accident de trajet",
        "rechute at", "maladie professionnelle", "maternite", "paternite", "adoption",
        "activite partielle", "chomage partiel",
    )):
        return 1.0
    if "maladie" in texte or "accident" in texte:
        return 0.8
    return 0.0


def _famille(ligne: Mapping[str, Any]) -> str:
    code = str(ligne.get("code_dixieme") or ligne.get("code") or "")
    return code.split("#", 1)[0].split(":")[1] if code.startswith("brut:") else ""


#: Indemnités de rupture : le dixième porte sur la rémunération de la période
#: d'acquisition (L3141-24), pas sur ce qui répare la perte de l'emploi. Le
#: préavis payé reste dans la base : il rémunère une période de travail.
_INDEMNITE_DE_RUPTURE = re.compile(
    r"\b(?:licenciement|rupture conv\w*|depart (?:en |a la )?retraite|mise (?:a la|en) retraite)\b"
)


def _est_indemnite_de_rupture(texte: str) -> bool:
    return bool(_INDEMNITE_DE_RUPTURE.search(texte)) and not any(
        mot in texte for mot in ("preavis", "compensatrice")
    )


def _complement(texte: str, famille: str) -> bool:
    if "evenement familial" in texte:
        return False
    return famille == "maintien_employeur" or texte.startswith((
        "maintien de salaire", "rappel maintien de salaire", "complement employeur",
        "indemnite complementaire", "garantie nette",
    ))


@dataclass(frozen=True)
class BaseDixieme:
    base: float | None
    reconstitution: float = 0.0
    complement_remplace: float = 0.0
    exclusions: float = 0.0
    regularisation: float = 0.0
    alertes: tuple[str, ...] = ()

    @property
    def ajustement(self) -> float:
        return round(self.reconstitution - self.complement_remplace - self.exclusions - self.regularisation, 2)


def calculer_base_dixieme(brut: float | None, lignes: Iterable[Mapping[str, Any]]) -> BaseDixieme:
    """Brut versé + salaire reconstitué - ce qui le rémunère déjà - exclusions.

    Le complément employeur est remplacé seulement si l'absence correspondante
    est reconstituée : déduction de L3141-24 I, signalée dans le rapport.
    Une régularisation sans affectation exploitable reste incluse et signalée.
    """
    absences: list[tuple[float, float, bool]] = []
    annexes: list[tuple[float, Any, bool]] = []
    complement = exclusions = regularisation = 0.0
    affectation_inconnue = False
    alertes: list[str] = []
    for ligne in lignes or []:
        if not isinstance(ligne, Mapping) or ligne.get("is_sous_total") or ligne.get("is_informative"):
            continue
        texte = texte_normalise(ligne.get("libelle"))
        famille = _famille(ligne)
        perte, gain = _montant(ligne, "perte"), _montant(ligne, "gain")
        if famille in {"retenue_absence_integrale", "retenue_absence_mois_complet", "complement_absence_integrale", "reduction_hs_absence", "absences_mois_precedent_non_retenues"}:
            annexes.append((perte - gain, ligne.get("dixieme_part_reconstituee"), bool(ligne.get("dixieme_hors_conges_payes"))))
            continue
        if not famille and "absence" in texte and not est_libelle_absence(texte):
            annexes.append((perte - gain, ligne.get("dixieme_part_reconstituee"), False))
            continue
        est_absence = famille in {"arret", "absence_maladie", "absence_ferie_non_paye", "absence_non_remuneree", "absence_injustifiee", "absence_entree_sortie", "absence_conges_payes", "absence_evenement_familial"} or est_libelle_absence(texte)
        if est_absence and perte > 0:
            nature = ligne.get("arret_type") or ligne.get("nature_absence") or texte
            part = part_reconstituee(nature)
            if famille in {"arret", "absence_maladie"} and not part and "therapeutique" not in texte_normalise(nature):
                part = 0.8
            hors_annexe = famille in {"absence_conges_payes", "absence_entree_sortie", "absence_evenement_familial"} or any(mot in texte for mot in ("conges payes", "entree ou sortie", "evenement familial"))
            absences.append((perte, part, hors_annexe))
            continue
        if gain > 0 and _complement(texte, famille):
            complement += gain
            continue
        if gain <= 0 or ligne.get("hors_brut"):
            continue
        exclue = any(mot in texte for mot in ("fin d annee", "prime de bilan", "interessement", "participation", "frais professionnel"))
        # Cass. soc. 06/07/2022, 21-11.118 : seule une gratification dont le
        # montant ET les bénéficiaires sont discrétionnaires est exclue ; le
        # mot « exceptionnelle » ne prouve pas ces conditions.
        exclue = exclue or ligne.get("gratification_discretionnaire") is True
        exclue = exclue or ligne.get("remunere_annee_conges_compris") is True
        exclue = exclue or _est_indemnite_de_rupture(texte)
        if exclue:
            exclusions += gain
        elif "exceptionnel" in texte or "13e mois" in texte or "13eme mois" in texte or "treizieme mois" in texte:
            alertes.append(f"Prime {ligne.get('libelle') or ''} comptée dans le dixième : à vérifier.")
        # La « Régularisation de congés payés » (CP-MAINT) est une indemnité de
        # congés : elle entre au brut de la période sans rien reconstituer.
        if ("regul" in texte or "rappel salaire" in texte or "rappel de salaire" in texte) and not texte.startswith(
            _REGULARISATION_DE_CONGES
        ):
            deja = ligne.get("dixieme_reconstitution_deja_comptee")
            if isinstance(deja, (int, float)) and 0 <= deja <= gain:
                regularisation += float(deja)
            else:
                alertes.append("Régularisation de salaire comptée dans le dixième : vérifier qu'elle ne fait pas double compte.")
    reconstitution = sum(perte * part for perte, part, _ in absences)
    for montant, part_explicite, hors_conges in annexes:
        if isinstance(part_explicite, (int, float)) and 0 <= part_explicite <= 1:
            reconstitution += montant * float(part_explicite)
            continue
        cible = [(perte, part) for perte, part, exclue in absences if not (hors_conges and exclue)]
        if not hors_conges and any(exclue for _, _, exclue in absences) and any(part > 0 for _, part, _ in absences):
            affectation_inconnue = True
            alertes.append("Retenue qui mêle congés et autres absences : base du dixième inconnue.")
            continue
        retenues = sum(perte for perte, _ in cible)
        if retenues:
            reconstitution += montant * sum(perte * part for perte, part in cible) / retenues
    reconstitution = round(reconstitution, 2)
    if reconstitution <= 0 and complement:
        alertes.append("Complément employeur sans absence repérée : compté dans le dixième, à vérifier.")
        complement = 0.0
    ajustement = round(reconstitution - complement - exclusions - regularisation, 2)
    return BaseDixieme(
        None if brut is None or affectation_inconnue else round(float(brut) + ajustement, 2),
        reconstitution, round(complement, 2), round(exclusions, 2), round(regularisation, 2),
        tuple(dict.fromkeys(alertes)),
    )


def ajustement_dixieme(lignes: Iterable[Mapping[str, Any]]) -> float:
    return calculer_base_dixieme(0.0, lignes).ajustement


def mois_de_periode(debut: date, fin: date) -> list[tuple[int, int]]:
    resultat = []
    annee, mois = debut.year, debut.month
    while (annee, mois) <= (fin.year, fin.month):
        resultat.append((annee, mois))
        annee, mois = (annee + 1, 1) if mois == 12 else (annee, mois + 1)
    return resultat


def bulletins_absents_en_clair(manquants: Iterable[tuple[int, int]]) -> str | None:
    """« Bulletins absents de Martine : 06/2025 à 09/2025, 12/2025. » Une phrase
    pour tous les mois, jamais une par mois (retour du 28/12/2026)."""
    suites: list[list[tuple[int, int]]] = []
    for annee, mois in sorted(set(manquants)):
        if suites and annee * 12 + mois == suites[-1][-1][0] * 12 + suites[-1][-1][1] + 1:
            suites[-1].append((annee, mois))
        else:
            suites.append([(annee, mois)])
    if not suites:
        return None

    def texte(m: tuple[int, int]) -> str:
        return f"{m[1]:02d}/{m[0]}"

    morceaux = [texte(s[0]) if len(s) == 1 else f"{texte(s[0])} à {texte(s[-1])}" for s in suites]
    un_seul = len(suites) == 1 and len(suites[0]) == 1
    return f"{'Bulletin absent' if un_seul else 'Bulletins absents'} de Martine : {', '.join(morceaux)}."


def calculer_base_periode(
    bulletins: Iterable[Mapping[str, Any]], *, debut: date, fin: date,
    brut_repris: float | None = None,
) -> BaseDixieme:
    """La période, sans inventer le salaire d'un mois absent.

    Un cumul déclaré sert d'ancrage au brut ; seules les corrections lisibles
    dans les bulletins s'y ajoutent. Les lignes manquantes sont signalées.
    Plusieurs contrats dans un même mois s'additionnent, jamais d'écrasement.
    """
    mois = set(mois_de_periode(debut, fin))
    resultats = []
    presents = set()
    alertes = []
    for bulletin in bulletins:
        cle = (int(bulletin["annee"]), int(bulletin["mois"]))
        if cle not in mois:
            continue
        presents.add(cle)
        resultat = calculer_base_dixieme(bulletin.get("brut"), bulletin.get("lignes") or [])
        resultats.append(resultat)
        alertes.extend(resultat.alertes)
    manquants = sorted(mois - presents)
    absents = bulletins_absents_en_clair(manquants)
    if absents:
        alertes.append(absents)
    if any(r.base is None for r in resultats):
        base = None
    elif brut_repris is not None:
        base = round(float(brut_repris) + sum(r.ajustement for r in resultats), 2)
    elif manquants or any(r.base is None for r in resultats) or not resultats:
        base = None
    else:
        base = round(sum(r.base or 0.0 for r in resultats), 2)
    return BaseDixieme(
        base, round(sum(r.reconstitution for r in resultats), 2),
        round(sum(r.complement_remplace for r in resultats), 2),
        round(sum(r.exclusions for r in resultats), 2),
        round(sum(r.regularisation for r in resultats), 2), tuple(dict.fromkeys(alertes)),
    )


def montant_dixieme(base: float | None, jours: float, droits: float, *, taux: float = 0.10) -> float | None:
    """L3141-24 I : dixième proportionné aux droits légaux de la période."""
    if base is None or droits <= 0:
        return None
    return round(float(base) * taux * max(float(jours), 0.0) / float(droits), 2)
