"""Valorisation des congés payés : réglage de la société (CP-MAINT, 03/12/2026).

Sources ouvertes le 06/12/2026 :
- C. trav. L3141-24 (Légifrance, en vigueur depuis le 24/04/2024) : I. l'indemnité
  est égale au dixième de la rémunération brute totale de la période de
  référence, au prorata du congé dû ; II. elle ne peut être inférieure à la
  rémunération qu'aurait perçue le salarié s'il avait continué à travailler.
  L'article ne fixe pas le moment de la comparaison.
- Service-public F33359 (vérifié le 06/02/2026) : « C'est le montant le plus
  avantageux qui est versé » ; l'indemnité « est versée à la date habituelle de
  paiement du salaire ».

Deux valeurs, rangées dans `companies.settings.valorisation_conges` :
- `plus_favorable` (défaut, clé absente) : chaque mois, le plus avantageux des
  deux ; c'est le calcul d'avant ce réglage, inchangé au centime ;
- `maintien` : chaque mois, le maintien de salaire. Le plus avantageux est
  calculé quand même ; l'écart est gardé au bulletin (`valorisation_conges`).
  À la fin de la période (mois du dernier jour de la période de référence) et
  à la sortie, le bulletin signale le reste dû, à verser par une ligne
  « Régularisation de congés payés ». La loi veut le plus avantageux : ce mode
  n'est tenable qu'avec cette alerte et cette ligne.

L'indemnité compensatrice de fin de contrat compare toujours les deux règles
(`calcul_indemnites_sortie`), quel que soit le réglage.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable, Mapping
from datetime import date, timedelta
from typing import Any

CLE_VALORISATION_CONGES = "valorisation_conges"
PLUS_FAVORABLE = "plus_favorable"
MAINTIEN = "maintien"
VALEURS_VALORISATION = (PLUS_FAVORABLE, MAINTIEN)

#: Libellé de la ligne que la RH saisit pour verser le reste dû (saisie du mois
#: ou prime du catalogue de ce nom).
LIBELLE_REGULARISATION_CONGES = "Régularisation de congés payés"
CODE_ALERTE_REGULARISATION = "conges_dixieme_a_regulariser"
#: Clé du bulletin (posée seulement au mode « maintien »).
CLE_BULLETIN = "valorisation_conges"
#: Clé de la photographie du dixième (cumuls lus) : l'écart déjà constaté.
CLE_PHOTOGRAPHIE = "valorisation"


def valorisation_des_parametres(parametres_paie: Mapping[str, Any] | None) -> str:
    """Le réglage lu dans `parametres_paie` (moteur) ; toute autre valeur vaut le défaut."""
    valeur = (parametres_paie or {}).get(CLE_VALORISATION_CONGES) if isinstance(parametres_paie, Mapping) else None
    return MAINTIEN if valeur == MAINTIEN else PLUS_FAVORABLE


def valorisation_de_la_societe(company: Mapping[str, Any] | None) -> str:
    """Le réglage lu dans la ligne `companies` (générateurs)."""
    reglages = (company or {}).get("settings") if isinstance(company, Mapping) else None
    return valorisation_des_parametres(reglages if isinstance(reglages, Mapping) else None)


def parametres_de_valorisation(company: Mapping[str, Any] | None) -> dict[str, str]:
    """La clé de `parametres_paie` (entreprise.json) : posée seulement au mode
    « maintien », pour que les autres bulletins restent identiques à la clé."""
    if valorisation_de_la_societe(company) == MAINTIEN:
        return {CLE_VALORISATION_CONGES: MAINTIEN}
    return {}


def valider_valorisation_conges(valeur: Any) -> str | None:
    """None retire la clé (défaut : le plus favorable chaque mois)."""
    if valeur is None:
        return None
    if valeur not in VALEURS_VALORISATION:
        raise ValueError(
            "La valorisation des congés payés est « Le plus favorable chaque mois » "
            "ou « Maintien chaque mois »."
        )
    return str(valeur)


def _normaliser(texte: Any) -> str:
    sans_accents = unicodedata.normalize("NFKD", str(texte or "")).encode("ascii", "ignore").decode()
    return " ".join(sans_accents.lower().split())


_LIBELLE_NORMALISE = _normaliser(LIBELLE_REGULARISATION_CONGES)


def est_ligne_de_regularisation(ligne: Mapping[str, Any]) -> bool:
    return _normaliser(ligne.get("libelle") or ligne.get("name")).startswith(_LIBELLE_NORMALISE)


def montant_regularise(lignes: Iterable[Any]) -> float:
    """Ce que les lignes « Régularisation de congés payés » versent (gain moins perte)."""
    total = 0.0
    for ligne in lignes or []:
        if isinstance(ligne, Mapping) and est_ligne_de_regularisation(ligne):
            gain = ligne.get("gain")
            if gain is None:
                gain = ligne.get("montant")
            total += float(gain or 0.0) - float(ligne.get("perte") or 0.0)
    return round(total, 2)


#: Blocs du bulletin où une ligne de saisie du mois peut se ranger.
BLOCS_DU_BULLETIN = ("details_conges", "calcul_du_brut", "details_absences")


def montant_regularise_du_bulletin(payslip_data: Mapping[str, Any] | None) -> float:
    donnees = payslip_data or {}
    return montant_regularise(
        ligne for bloc in BLOCS_DU_BULLETIN for ligne in (donnees.get(bloc) or [])
    )


def ecart_du_mois(maintien: float, plus_favorable: float) -> dict[str, float]:
    """Ce que le mois aurait versé au plus favorable, et l'écart non versé."""
    m = round(float(maintien or 0.0), 2)
    p = round(max(float(plus_favorable or 0.0), m), 2)
    return {"maintien": m, "plus_favorable": p, "ecart": round(p - m, 2)}


def ecart_des_bulletins(bulletins: Iterable[Mapping[str, Any]]) -> dict[str, float]:
    """Somme, sur les bulletins de la période, des écarts et des régularisations."""
    ecart = regularise = 0.0
    for donnees in bulletins or []:
        bloc = (donnees or {}).get(CLE_BULLETIN) or {}
        ecart += float(bloc.get("ecart") or 0.0)
        regularise += montant_regularise_du_bulletin(donnees)
    return {"ecart_avant_mois": round(ecart, 2), "regularise_avant_mois": round(regularise, 2)}


def fin_de_periode(debut: date) -> date:
    """Dernier jour de la période de référence commencée le `debut`."""
    try:
        lendemain = debut.replace(year=debut.year + 1)
    except ValueError:  # 29 février
        lendemain = debut.replace(year=debut.year + 1, day=28)
    return lendemain - timedelta(days=1)


def _euros(x: float) -> str:
    return f"{x:,.2f} €".replace(",", " ").replace(".", ",")


def alerte_de_fin_de_periode(
    photographie: Mapping[str, Any] | None,
    *,
    ecart_mois: float,
    regularise_mois: float,
    annee: int,
    mois: int,
    sortie: bool,
) -> dict[str, Any] | None:
    """L'alerte du dernier mois de la période (ou de la sortie) quand le dixième
    a dépassé le maintien versé ; None sinon, ou hors de ces mois."""
    valorisation = (photographie or {}).get(CLE_PHOTOGRAPHIE) if isinstance(photographie, Mapping) else None
    if not isinstance(valorisation, Mapping):
        valorisation = {}
    try:
        debut = date.fromisoformat(str(valorisation.get("debut") or "")[:10])
    except ValueError:
        debut = None
    fin = fin_de_periode(debut) if debut else None
    dernier_mois = fin is not None and (fin.year, fin.month) == (annee, mois)
    if not (dernier_mois or sortie):
        return None
    avant = valorisation.get("ecart_avant_mois")
    deja = float(valorisation.get("regularise_avant_mois") or 0.0)
    connu = avant is not None
    reste = round(float(avant or 0.0) + float(ecart_mois or 0.0) - deja - float(regularise_mois or 0.0), 2)
    if connu and reste < 0.01:
        return None
    if not connu and float(ecart_mois or 0.0) < 0.01:
        return None
    periode = (
        f"du {debut:%d/%m/%Y} au {fin:%d/%m/%Y}" if debut and fin else "de la période en cours"
    )
    quand = "la sortie" if sortie and not dernier_mois else "la fin de la période"
    montant = _euros(max(reste, 0.0))
    message = (
        f"Congés payés valorisés au maintien chaque mois (réglage de la société) : sur la période {periode}, "
        f"la règle du dixième dépasse le maintien versé de {montant}. La loi veut le plus avantageux "
        f"(C. trav. L3141-24) : à {quand}, saisir une ligne « {LIBELLE_REGULARISATION_CONGES} » de {montant}."
    )
    if not connu:
        message += " Les bulletins d'avant ce mois n'ont pas pu être relus : vérifier le montant sur le tableau des congés."
    return {
        "code": CODE_ALERTE_REGULARISATION,
        "severity": "warning",
        "critique": False,
        "message": message,
        "montant": max(reste, 0.0),
    }


def _mode_du_contexte(contexte: Any) -> str:
    entreprise = getattr(contexte, "entreprise", None) or {}
    return valorisation_des_parametres(entreprise.get("parametres_paie") if isinstance(entreprise, Mapping) else None)


def texte_du_maintien(contexte: Any, indemnite: float) -> str | None:
    """La phrase d'arbitrage du bulletin au réglage « maintien chaque mois »."""
    if _mode_du_contexte(contexte) != MAINTIEN:
        return None
    return (
        f"L'indemnité de congés payés est calculée au maintien de salaire ({_euros(float(indemnite or 0.0))}), "
        "selon le réglage de la société ; la règle du dixième est comparée à la fin de la période "
        "et à la sortie, et l'écart éventuel versé par une régularisation."
    )


def bloc_et_alerte_du_bulletin(
    contexte: Any, lignes_du_brut: Iterable[Any], annee: int, mois: int, *, sortie: bool
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """(bloc `valorisation_conges` du bulletin, alerte de fin de période) ; (None, None) par défaut."""
    if _mode_du_contexte(contexte) != MAINTIEN:
        return None, None
    calcule = getattr(contexte, "valorisation_conges_du_mois", None)
    du_mois = calcule or ecart_du_mois(0.0, 0.0)
    regularise = montant_regularise(lignes_du_brut)
    photographie = (getattr(contexte, "cumuls", None) or {}).get("reference_dixieme_conges")
    alerte = alerte_de_fin_de_periode(
        photographie,
        ecart_mois=float(du_mois.get("ecart") or 0.0),
        regularise_mois=regularise,
        annee=annee,
        mois=mois,
        sortie=sortie,
    )
    # Un bulletin sans congé, sans régularisation ni alerte reste identique à la clé.
    if not (calcule or regularise or alerte):
        return None, None
    return {"mode": MAINTIEN, **du_mois, "regularise": regularise}, alerte
