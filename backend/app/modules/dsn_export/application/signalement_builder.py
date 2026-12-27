"""Le fichier d'un signalement d'arrêt (04) ou de reprise anticipée (05).

Les données identifiantes sont celles de la DSN mensuelle (cahier technique
2026.1, § 2.5.1 : sinon le signalement n'aboutit pas) : mêmes lectures de la
fiche, puis filtrage par les rubriques permises de la nature. La norme suit la
date d'envoi, celle de la constitution du fichier (`domain/norme`).
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from app.modules.dsn_export.application.builder import (
    DsnBuildError,
    build_entreprise,
    build_envoi,
    build_etablissement,
)
from app.modules.dsn_export.domain.contract_map import (
    debut_du_contrat,
    iso_to_dsn_date,
    numero_du_contrat,
)
from app.modules.dsn_export.domain.evenements import (
    MOTIFS_ACCIDENT,
    dernier_jour_travaille,
    dsn,
)
from app.modules.dsn_export.domain.norme import norme_du_signalement
from app.modules.dsn_export.domain.settings import DsnSettings
from app.modules.dsn_export.domain.signalements import SignalementAFaire
from app.modules.dsn_export.domain.societe_de_test import essai_impose
from app.modules.dsn_export.domain.usages_signalement import NATURE_ARRET, filtrer
from app.modules.dsn_export.domain.writer import ecrire_blocs

#: Type du contact chez le déclaré pour les IJ (S20.G00.07.004).
CONTACT_IJ = "01"


def _manque(champ: str) -> DsnBuildError:
    return DsnBuildError(f"Signalement impossible : {champ} manquant sur la fiche du salarié.")


def _individu(employee: Dict[str, Any]) -> Dict[str, str]:
    nir = str(employee.get("nir") or "").replace(" ", "").upper()[:13]
    ntt = str(employee.get("ntt") or "")
    if not nir and not ntt:
        raise _manque("numéro de sécurité sociale")
    naissance = iso_to_dsn_date(employee.get("date_naissance") or employee.get("birth_date"))
    nom = str(employee.get("last_name") or "").upper()
    prenom = str(employee.get("first_name") or "").strip()
    for champ, valeur in (("nom", nom), ("prénom", prenom), ("date de naissance", naissance)):
        if not valeur:
            raise _manque(champ)
    rubriques = {
        "S21.G00.30.001": nir,
        "S21.G00.30.002": nom,
        "S21.G00.30.004": prenom,
        "S21.G00.30.006": naissance,
        "S21.G00.30.019": str(employee.get("matricule") or employee.get("time_tracking_id") or ""),
        "S21.G00.30.020": ntt,
    }
    if employee.get("nom_usage"):
        rubriques["S21.G00.30.003"] = str(employee["nom_usage"]).upper()
    return rubriques


def _debut_contrat(employee: Dict[str, Any]) -> date:
    try:
        return date.fromisoformat(debut_du_contrat(employee))
    except ValueError:
        raise _manque("date d'embauche") from None


def _contrat(employee: Dict[str, Any], debut: date, siret: str) -> Dict[str, str]:
    return {
        "S21.G00.40.001": dsn(debut),
        "S21.G00.40.009": numero_du_contrat(employee),
        "S21.G00.40.019": siret[:14],
    }


def _arret(s: SignalementAFaire, debut_contrat: Optional[date], settings: DsnSettings) -> Dict[str, str]:
    rubriques = {
        "S21.G00.60.001": s.motif,
        "S21.G00.60.002": dsn(
            dernier_jour_travaille(s.motif, s.debut, debut_contrat, s.date_accident)
        ),
        "S21.G00.60.003": dsn(s.fin_prevue),
    }
    if s.motif in MOTIFS_ACCIDENT:
        # La date saisie sur l'arrêt ; sinon le premier jour d'arrêt, signalé
        # « à vérifier » sur la ligne. Jamais avant le contrat (SIG-14).
        accident = s.date_accident or s.debut
        rubriques["S21.G00.60.012"] = dsn(max(accident, debut_contrat) if debut_contrat else accident)
    if s.nature == NATURE_ARRET:
        rubriques["S21.G00.60.004"] = "01" if s.subrogation else "02"
        if s.subrogation:
            compte = next((v for v in settings.versements if v.get("iban")), None)
            if not compte:
                raise DsnBuildError(
                    "Signalement impossible : subrogation sans IBAN de l'employeur "
                    "(réglages DSN, versements)."
                )
            rubriques.update({
                "S21.G00.60.005": dsn(s.debut),
                "S21.G00.60.006": dsn(s.fin_prevue),
                "S21.G00.60.007": str(compte.get("iban") or ""),
                "S21.G00.60.008": str(compte.get("bic") or ""),
            })
    else:
        rubriques["S21.G00.60.010"] = dsn(s.date_reprise)
        rubriques["S21.G00.60.011"] = "01"
    return rubriques


def construire_signalement(
    company: Dict[str, Any],
    employee: Dict[str, Any],
    signalement: SignalementAFaire,
    *,
    settings: DsnSettings,
    essai: bool,
    constitue_le: date,
) -> str:
    # Société de test : fichier d'essai, quel que soit le choix de l'appelant.
    essai = essai_impose(company, essai)
    nature = signalement.nature
    norme = norme_du_signalement(constitue_le)
    individu = _individu(employee)
    debut_contrat = _debut_contrat(employee)
    entreprise = build_entreprise(company, settings=settings, norme=norme)
    etablissement = build_etablissement(company, entreprise, settings=settings, norme=norme)
    declaration = {
        "S20.G00.05.001": nature,
        "S20.G00.05.002": "01",
        "S20.G00.05.003": "11",
        "S20.G00.05.004": "1",
        "S20.G00.05.007": dsn(constitue_le),
    }
    # Contact chez le déclaré (1,2) : celui des indemnités journalières (type 01).
    contacts = [
        {
            "S20.G00.07.001": c.nom,
            "S20.G00.07.002": c.telephone,
            "S20.G00.07.003": c.email,
            "S20.G00.07.004": c.code_destinataire,
        }
        for c in settings.contacts_declaration
        if c.code_destinataire == CONTACT_IJ
    ][:1]
    if not contacts:
        raise DsnBuildError(
            "Signalement impossible : aucun contact pour les indemnités journalières "
            "(type 01) dans les réglages DSN."
        )
    blocs: List[Dict[str, str]] = [
        build_envoi(essai=essai, settings=settings, norme=norme).rubriques,
        declaration,
        *contacts,
        entreprise.rubriques,
        etablissement.rubriques,
        *(org.rubriques for org in etablissement.organismes_psc),
        individu,
        _contrat(employee, debut_contrat, etablissement.siret),
        _arret(signalement, debut_contrat, settings),
    ]
    return ecrire_blocs([filtrer(bloc, nature) for bloc in blocs])
