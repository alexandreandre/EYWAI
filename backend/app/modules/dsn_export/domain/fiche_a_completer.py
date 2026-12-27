"""Ce que la fiche d'un salarié doit porter pour que sa DSN passe DSN-VAL.

Le constructeur de DSN n'invente jamais une valeur : une rubrique sans source
reste absente du fichier, et DSN-VAL refuse. Ces contrôles le disent avant,
sur la fiche, avec la rubrique en cause (CST-03, CCH-11, CCH-12, SIG-11). Ils
lisent les mêmes sources que le constructeur, dans le même ordre.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Dict, List, Optional

from app.modules.dsn_export.domain.contract_map import (
    debut_du_contrat,
    fin_reprise_du_contrat,
    iso_to_dsn_date,
)
from app.modules.dsn_export.domain.pays_naissance import commune_et_departement
from app.modules.pcs_ese.domain.referentiel import code_valide

#: Les colonnes de `employees` que ces contrôles lisent : un écran qui les lance
#: les demande toutes, sinon une colonne pas lue passerait pour vide.
COLONNES_DE_LA_FICHE = (
    "contract_type",
    "contract_end_date",
    "hire_date",
    "nir",
    "date_naissance",
    "lieu_naissance",
    "adresse",
    "classification_conventionnelle",
    "specificites_paie",
)

_DISPOSITIFS_APPRENTISSAGE = {"64", "65", "66", "81"}


@dataclass(frozen=True)
class ManqueFiche:
    #: Le champ en mots simples, tel que la RH le cherche sur la fiche.
    champ: str
    #: Le détail, rubrique DSN comprise, sans nom de salarié.
    message: str
    #: Faux : DSN-VAL le signale sans refuser la déclaration (SIG).
    bloquant: bool = True


def _dict(valeur: Any) -> Dict[str, Any]:
    return valeur if isinstance(valeur, dict) else {}


def _jour(valeur: Any) -> Optional[date]:
    try:
        return date.fromisoformat(str(valeur or "")[:10])
    except ValueError:
        return None


def _date_de_naissance(employee: Dict[str, Any]) -> List[ManqueFiche]:
    """Absente, impossible, ou d'une autre année que celle du NIR (S21.G00.30.006)."""
    saisie = employee.get("date_naissance") or employee.get("birth_date")
    if not saisie:
        return [ManqueFiche(
            "date de naissance",
            "Date de naissance (S21.G00.30.006) manquante : rubrique obligatoire",
        )]
    naissance = _jour(saisie)
    if naissance is None:
        return [ManqueFiche(
            f"date de naissance « {saisie} » impossible",
            f"Date de naissance (S21.G00.30.006) « {saisie} » : cette date n'existe pas (CSL-11)",
        )]
    annee_du_nir = str(employee.get("nir") or "").replace(" ", "")[1:3]
    if annee_du_nir.isdigit() and len(annee_du_nir) == 2 and annee_du_nir != f"{naissance:%y}":
        return [ManqueFiche(
            f"date de naissance de {naissance.year}, numéro de sécurité sociale de « {annee_du_nir} »",
            "Date de naissance (S21.G00.30.006) d'une autre année que celle du numéro de "
            "sécurité sociale (CCH-11) : l'un des deux est à corriger sur la fiche",
        )]
    return []


def manques_fiche_dsn(employee: Dict[str, Any]) -> List[ManqueFiche]:
    """Les manques de la fiche, un par rubrique, dans l'ordre de la fiche."""
    classification = _dict(employee.get("classification_conventionnelle"))
    specs = _dict(employee.get("specificites_paie"))
    reprise = _dict(employee.get("dsn_reprise") or specs.get("dsn_reprise"))
    type_contrat = str(employee.get("contract_type") or "").strip()
    apprenti = "apprenti" in type_contrat.lower() or (
        str(classification.get("dispositif_politique_publique") or "")
        in _DISPOSITIFS_APPRENTISSAGE
    )
    cdd = type_contrat.upper() == "CDD"
    # Déclarés en CDD (nature 02) et en convention de stage (nature 29).
    professionnalisation = "professionnalisation" in type_contrat.lower()
    stage = type_contrat.lower() == "stage"
    manques: List[ManqueFiche] = []

    pcs = str(classification.get("pcs") or employee.get("pcs") or "").strip()
    if not pcs:
        manques.append(ManqueFiche(
            "code PCS-ESE",
            "Code PCS-ESE (S21.G00.40.004) manquant : rubrique obligatoire, "
            "à saisir sur la fiche (classification)",
        ))
    elif not code_valide(pcs):
        # CRE-11 (cahier technique 2026.1.2, p. 183) : seules les 430 valeurs de la table DSN
        # PCSESE passent, « 9999 » compris, minuscules et majuscules comptées (p. 88).
        manques.append(ManqueFiche(
            f"code PCS-ESE « {pcs} » hors liste",
            f"Code PCS-ESE (S21.G00.40.004) « {pcs} » absent de la liste officielle "
            "(table DSN PCSESE, contrôle CRE-11) : à choisir dans la liste sur la fiche",
        ))

    manques.extend(_date_de_naissance(employee))

    if not commune_et_departement(employee.get("lieu_naissance") or "")[0].strip(" .,'/-"):
        # Né en France : commune obligatoire ; à l'étranger : elle, ou le pays en
        # toutes lettres (S21.G00.30.029), que la fiche ne porte pas.
        manques.append(ManqueFiche(
            "lieu de naissance",
            "Lieu de naissance (S21.G00.30.007) manquant : rubrique obligatoire "
            "(CCH-11), commune à saisir sur la fiche",
        ))
    adresse = _dict(employee.get("adresse") or employee.get("address"))
    code_postal = str(adresse.get("code_postal") or adresse.get("postal_code") or "").strip()
    if code_postal and not re.fullmatch(r"[0-9]{5}", code_postal):
        manques.append(ManqueFiche(
            f"code postal « {code_postal} » (5 chiffres attendus)",
            f"Code postal du salarié (S21.G00.30.009) « {code_postal} » : 5 chiffres "
            "attendus (CSL-01)",
        ))
    if not code_postal:
        manques.append(ManqueFiche(
            "code postal de l'adresse",
            "Code postal du salarié (S21.G00.30.009) manquant : attendu avec "
            "l'adresse (CCH-12)",
        ))
    elif not str(adresse.get("ville") or adresse.get("city") or "").strip():
        manques.append(ManqueFiche(
            "ville de l'adresse",
            "Ville du salarié (S21.G00.30.010) manquante : obligatoire avec le code "
            "postal (CCH-11)",
        ))

    if not type_contrat:
        # Sans type, le constructeur déclarerait un CDI (nature 01).
        manques.append(ManqueFiche(
            "type de contrat",
            "Type de contrat manquant : la nature du contrat (S21.G00.40.007) "
            "serait déclarée en CDI",
        ))

    if cdd or apprenti or professionnalisation or stage:
        fin = (
            employee.get("contract_end_date")
            or employee.get("date_fin_contrat")
            or fin_reprise_du_contrat(reprise, iso_to_dsn_date(debut_du_contrat(employee)))
        )
        if not fin:
            manques.append(ManqueFiche(
                "date de fin prévue du contrat",
                "Date de fin prévisionnelle (S21.G00.40.010) manquante : "
                "obligatoire pour un CDD, un contrat d'apprentissage ou de "
                "professionnalisation à terme et un stage",
            ))
        debut, terme = _jour(debut_du_contrat(employee)), _jour(employee.get("contract_end_date"))
        if debut and terme and terme < debut:
            manques.append(ManqueFiche(
                f"fin de contrat ({terme:%d/%m/%Y}) avant son début ({debut:%d/%m/%Y})",
                "Date de fin prévisionnelle (S21.G00.40.010) avant le début du contrat "
                "(CCH-11) : à corriger sur la fiche",
            ))
    if apprenti and not (
        employee.get("niveau_diplome_prepare") or reprise.get("niveau_diplome_prepare")
    ):
        manques.append(ManqueFiche(
            "niveau de diplôme préparé",
            "Niveau de diplôme préparé (S21.G00.30.025) manquant : "
            "obligatoire en apprentissage",
        ))
    if cdd and not (
        classification.get("motif_recours")
        or employee.get("motif_recours_cdd")
        or reprise.get("motif_recours")
    ):
        manques.append(ManqueFiche(
            "motif de recours du CDD",
            "Motif de recours au CDD (S21.G00.40.021) manquant : attendu par DSN-VAL",
            bloquant=False,
        ))
    return manques


def fiche_a_completer(employee: Dict[str, Any]) -> List[str]:
    """Les manques de la fiche, un message par rubrique, sans nom de salarié."""
    return [manque.message for manque in manques_fiche_dsn(employee)]


#: Repère des avertissements de l'aperçu DSN qui renvoient à une fiche.
CODE_A_VOIR_SUR_LA_FICHE = "a_voir_sur_la_fiche"


def _fiche_cadre(employee: Dict[str, Any]) -> bool:
    statut = str(employee.get("statut") or "").strip().lower().replace(" ", "").replace("-", "")
    return "cadre" in statut and "noncadre" not in statut


def statut_dsn_contredit_la_fiche(employee: Dict[str, Any]) -> str | None:
    """La DSN déclare cadre ou non-cadre d'après le statut conventionnel repris
    de l'ancienne DSN avant le statut de la fiche (constructeur, S21.G00.40.002
    et .003). Quand les deux ne disent pas la même chose, la RH tranche sur la
    fiche (Lyon, 17/11/2026)."""
    from app.modules.dsn_export.domain.contract_map import map_statut_categoriel_rc

    classification = _dict(employee.get("classification_conventionnelle"))
    code = str(classification.get("code_statut_dsn") or "").strip()
    if not code:
        return None
    fiche_cadre = _fiche_cadre(employee)
    dsn_cadre = map_statut_categoriel_rc(code, fiche_cadre=fiche_cadre) in ("01", "02")
    if fiche_cadre == dsn_cadre:
        return None
    return (
        f"la fiche dit « {'Cadre' if fiche_cadre else 'Non-cadre'} », la DSN déclare "
        f"« {'cadre' if dsn_cadre else 'non-cadre'} » (statut conventionnel {code} repris "
        "de l'ancienne DSN) : vérifiez le statut sur la fiche"
    )


def avertissements_de_la_fiche(employee: Dict[str, Any]) -> List[str]:
    """Ce que l'aperçu DSN signale sur la fiche sans bloquer : statut cadre
    contradictoire, code PCS-ESE « 9999 » (valeur de la liste, mais à compléter)."""
    avertissements = []
    contradiction = statut_dsn_contredit_la_fiche(employee)
    if contradiction:
        avertissements.append(contradiction[0].upper() + contradiction[1:])
    classification = _dict(employee.get("classification_conventionnelle"))
    pcs = str(classification.get("pcs") or employee.get("pcs") or "").strip()
    if pcs == "9999":
        avertissements.append(
            "Code PCS-ESE « 9999 » (S21.G00.40.004) : code à compléter sur la fiche"
        )
    return avertissements
