"""Salaire de base mensuel sur lequel un bulletin déjà généré a été établi.

Sert au rappel de salaire : quand une revalorisation est enregistrée après
coup, seuls les mois réellement payés à l'ancien taux sont à rappeler. Le
bulletin porte cette information dans `parametres.salaire_base_mensuel`
depuis le 13/09/2026 ; pour les bulletins antérieurs, on relit la ligne
« Salaire de base » (taux horaire × heures mensuelles de base).

Sans cette lecture, salarié 086 (Colorplast) se voyait rappeler 16,69 € en
juillet pour un juin déjà payé au SMIC revalorisé — et chaque bulletin
suivant l'aurait rappelé à nouveau.

Un mois complet se lit au montant payé, pas en taux × heures (Cartol,
octobre 2026) : le taux imprimé a quatre décimales (151,67 h × 14,9296 =
2 264,37 € pour 2 264,38 € payés, un rappel de 0,01 € chez onze salariés), et
un contrat de 37,5 h repris du cabinet paie ses 162,5 h au taux de base
(relu 2 515,39 € au lieu de 2 695 €, un faux rappel de 50 €).
"""

from __future__ import annotations

from typing import Any, Mapping

from . import legal_constants as lc


def _duree_hebdo(duree_hebdo: Any) -> float:
    try:
        duree = float(duree_hebdo or 0)
    except (TypeError, ValueError):
        duree = 0.0
    return duree if duree > 0 else lc.DUREE_LEGALE_HEBDO


def heures_base_mensuelles(duree_hebdo: Any) -> float:
    """Heures mensuelles payées au taux de base : 151,67 à temps plein, au
    prorata en deçà de 35 h. Au-delà de 35 h, le surplus est structurel et
    payé majoré, hors du salaire de base mensuel."""
    return round(min(_duree_hebdo(duree_hebdo), lc.DUREE_LEGALE_HEBDO) * 52 / 12, 2)


def heures_contrat_mensuelles(duree_hebdo: Any) -> float:
    """Toutes les heures mensuelles du contrat, structurelles comprises : 162,5
    pour 37,5 h. Un cabinet peut les payer toutes au taux de base."""
    return round(_duree_hebdo(duree_hebdo) * 52 / 12, 2)


def _nombre(valeur: Any) -> float | None:
    if isinstance(valeur, bool) or not isinstance(valeur, (int, float)):
        return None
    return float(valeur)


def _a_des_heures_structurelles(lignes: list[Any]) -> bool:
    return any(
        isinstance(ligne, Mapping) and "structurelle" in str(ligne.get("libelle") or "").lower()
        for ligne in lignes
    )


def base_mensuelle_du_bulletin(
    payslip_data: Mapping[str, Any] | None,
    heures_base: float | None,
    heures_contrat: float | None = None,
) -> float | None:
    """Salaire de base mensuel appliqué par ce bulletin, ou None si illisible.

    - Mois complet (la ligne paie entre les heures de base et celles du
      contrat) : le montant payé fait foi.
    - Mois d'entrée ou de sortie (moins d'heures) : on reconstruit le mensuel
      depuis le taux horaire plutôt que de lire le montant proratisé. Sans ligne
      d'heures structurelles, la ligne de base porte toutes les heures du
      contrat : taux × heures du contrat ; sinon taux × heures de base.
    - Sans taux (forfait), le montant de la ligne fait foi.
    """
    if not isinstance(payslip_data, Mapping):
        return None
    parametres = payslip_data.get("parametres") or {}
    memorise = _nombre(parametres.get("salaire_base_mensuel")) if isinstance(parametres, Mapping) else None
    if memorise and memorise > 0:
        return round(memorise, 2)

    lignes = payslip_data.get("calcul_du_brut") or []
    plafond_contrat = max(heures_contrat or 0.0, heures_base or 0.0)
    for ligne in lignes:
        if not isinstance(ligne, Mapping):
            continue
        libelle = str(ligne.get("libelle") or "").strip().lower()
        if not libelle.startswith("salaire de base"):
            continue
        taux = _nombre(ligne.get("taux"))
        gain = _nombre(ligne.get("gain"))
        quantite = _nombre(ligne.get("quantite"))
        if (
            gain
            and gain > 0
            and quantite is not None
            and heures_base
            and heures_base - 0.01 <= quantite <= plafond_contrat + 0.01
        ):
            return round(gain, 2)
        if taux and taux > 0 and heures_base:
            heures = heures_base
            if (
                heures_contrat
                and heures_contrat > heures_base
                and not _a_des_heures_structurelles(lignes)
            ):
                heures = heures_contrat
            return round(taux * heures, 2)
        if gain and gain > 0:
            return round(gain, 2)
        return None
    return None
