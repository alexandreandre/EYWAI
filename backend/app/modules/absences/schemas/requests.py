"""
Schémas Pydantic entrée API du module absences.

Migrés depuis schemas/absence.py — comportement identique.
"""

from datetime import date
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, field_validator, model_validator

from app.modules.absences.domain.date_accident import refus_date_accident
from app.modules.absences.domain.enums import IJSS_ELIGIBLE_TYPES
from app.shared.domain.absence_calendar import daterange_days
from app.shared.domain.conge_parental import (
    SOUS_TYPE_CONGE_PARENTAL,
    TYPE_DEMANDE_CONGE_PARENTAL,
)

AbsenceType = Literal[
    "conge_paye",
    "rtt",
    "jtc",
    "repos_senior",
    "sans_solde",
    "repos_compensateur",
    "recuperation_modulation",
    "evenement_familial",
    "arret_maladie",
    "arret_at",
    "arret_paternite",
    "arret_maternite",
    "arret_maladie_pro",
]
AbsenceStatus = Literal["pending", "validated", "rejected", "cancelled"]

ArretType = Literal[
    "maladie_simple",
    "accident_travail",
    "maladie_professionnelle",
    "accident_trajet",
    "mi_temps_therapeutique",
    "ald",
    "rechute_at",
    "arret_exceptionnel",
    # Congés de parentalité (congé maternité, congé paternité) : sans carence,
    # maintien selon le réglage de la société (éteint par défaut).
    "maternite",
    "paternite",
    "adoption",
    # L1225-46-2 : indemnité de la CPAM, jamais de maintien (voir le moteur).
    "conge_supplementaire_naissance",
]

# Liste canonique du domaine (arrêts ouvrant les IJSS) : le front
# (ARRET_PRINCIPAL_TYPES) et le script de réparation gardent la même source.
_ARRETS_TYPES_PRINCIPAUX = IJSS_ELIGIBLE_TYPES

# Garde-fou de saisie : une période d'arrêt au-delà de ~3 ans est presque
# sûrement une faute de frappe sur l'année (l'expansion calendaire stockerait
# des milliers de jours et le calendrier serait réécrit sur autant de mois).
_PERIODE_ARRET_MAX_JOURS = 1096


class AbsenceRequestCreate(BaseModel):
    """Schéma pour la création d'une demande d'absence par un employé."""

    employee_id: str
    type: AbsenceType
    # Saisie jour par jour (congés, mi-temps thérapeutique, historique)…
    selected_days: List[date] = []
    # …ou saisie par période calendaire (arrêts) : le serveur étend en jours,
    # week-ends et fériés compris (spec 2026-09-01 arrêts jours calendaires).
    date_debut: Optional[date] = None
    date_fin: Optional[date] = None
    comment: str | None = None
    attachment_url: str | None = None
    filename: str | None = None
    event_subtype: str | None = (
        None  # Requis si type = evenement_familial (ex: mariage_salarie, deces_enfant)
        # ; « conge_parental_education » sur un sans solde : congé parental.
    )
    arret_type: Optional[ArretType] = None
    # Demi-journées : {"2026-09-14": "matin"} — un jour absent de ce dict est
    # un jour plein. Réservé aux compteurs en jours (CP, RTT — demande Gaëlle
    # 07/09 — puis JTC — demande Vanessa 07/09 — et congé sans solde, dont le moteur
    # retient la demi-journée) : les arrêts sont calendaires
    # par construction, le repos compensateur se prend en HEURES
    # (heures_par_jour), et l'événement familial reste au jour plein (droits
    # légaux comptés en jours).
    demi_journees: Optional[Dict[date, Literal["matin", "apres_midi"]]] = None
    # Repos compensateur en HEURES : {"2026-09-14": 2.0}. La journée reste
    # travaillée au calendrier, seul le compteur (en heures) est débité.
    heures_par_jour: Optional[Dict[date, float]] = None
    # Accident du travail ou de trajet, maladie professionnelle : date de
    # l'accident ou de la première constatation (DSN 60.012). Facultative.
    date_accident: Optional[date] = None
    # Arrêt saisi par la RH : case « subrogation » cochée ou non (retour d'Elsa
    # du 16/11). Absente : la règle de la société décide, comme avant.
    subrogation_active: Optional[bool] = None

    @model_validator(mode="after")
    def date_accident_coherente(self) -> "AbsenceRequestCreate":
        if self.date_accident is None:
            return self
        jours = [d for d in (self.date_debut, *self.selected_days) if d]
        refus = refus_date_accident(str(self.type), self.date_accident, min(jours) if jours else None)
        if refus:
            raise ValueError(refus)
        return self

    @model_validator(mode="after")
    def heures_par_jour_reservees_aux_repos(self) -> "AbsenceRequestCreate":
        if not self.heures_par_jour:
            return self
        if self.type not in ("repos_compensateur", "recuperation_modulation"):
            raise ValueError(
                "La prise en heures n'est disponible que pour le repos "
                "compensateur et la récupération."
            )
        jours = set(self.selected_days)
        hors_selection = [d for d in self.heures_par_jour if d not in jours]
        if hors_selection:
            raise ValueError(
                "Chaque prise en heures doit correspondre à un jour sélectionné."
            )
        if set(self.heures_par_jour) != jours:
            # Tout-ou-rien : une demande mixte (heures sur certains jours,
            # journées entières sur d'autres) aurait deux traitements
            # calendrier différents dans la même demande — les jours
            # « journée entière » ne seraient pas projetés non plus.
            raise ValueError(
                "Repos en heures : saisissez les heures pour chaque jour "
                "sélectionné (ou aucune pour des journées entières)."
            )
        for d, h in self.heures_par_jour.items():
            if not (0 < float(h) <= 12):
                raise ValueError(
                    f"Heures de repos invalides le {d.isoformat()} : "
                    "saisir entre 0 et 12 heures."
                )
        return self

    def est_conge_parental(self) -> bool:
        return (
            self.type == TYPE_DEMANDE_CONGE_PARENTAL
            and self.event_subtype == SOUS_TYPE_CONGE_PARENTAL
        )

    @model_validator(mode="after")
    def sous_type_coherent(self) -> "AbsenceRequestCreate":
        """« Congé parental d'éducation » ne qualifie qu'un congé sans solde, et se
        prend en journées entières. Les autres sous-types restent ceux de
        l'événement familial (ignorés ailleurs, comme avant)."""
        if self.event_subtype != SOUS_TYPE_CONGE_PARENTAL:
            return self
        if not self.est_conge_parental():
            raise ValueError(
                "Le sous-type « congé parental d'éducation » ne s'applique qu'à un "
                "congé sans solde."
            )
        if self.demi_journees:
            raise ValueError(
                "Un congé parental d'éducation se prend en journées entières, "
                "pas en demi-journées."
            )
        return self

    @model_validator(mode="after")
    def demi_journees_reservees_aux_cp(self) -> "AbsenceRequestCreate":
        if not self.demi_journees:
            return self
        if self.type not in ("conge_paye", "rtt", "jtc", "sans_solde"):
            raise ValueError(
                "La demi-journée n'est disponible que pour les congés payés, "
                "les RTT, les JTC et les congés sans solde."
            )
        jours = set(self.selected_days)
        hors_selection = [d for d in self.demi_journees if d not in jours]
        if hors_selection:
            raise ValueError(
                "Chaque demi-journée doit correspondre à un jour sélectionné "
                f"(hors sélection : {', '.join(d.isoformat() for d in sorted(hors_selection))})."
            )
        return self

    @model_validator(mode="after")
    def arret_type_required_for_arrets(self) -> "AbsenceRequestCreate":
        if self.type in _ARRETS_TYPES_PRINCIPAUX and self.arret_type is None:
            raise ValueError(
                "Le type d'arrêt est obligatoire pour ce type d'absence (arrêt / congé pathologique)."
            )
        return self

    @model_validator(mode="after")
    def periode_ou_jours(self) -> "AbsenceRequestCreate":
        a_periode = self.date_debut is not None or self.date_fin is not None
        if a_periode:
            if self.date_debut is None or self.date_fin is None:
                raise ValueError(
                    "Un congé parental doit porter son premier jour ET sa fin prévue."
                    if self.est_conge_parental()
                    else "Une période d'arrêt doit porter une date de début ET une date de fin."
                )
            if self.date_fin < self.date_debut:
                raise ValueError(
                    "La date de fin de l'arrêt est antérieure à sa date de début."
                )
            if self.selected_days:
                raise ValueError(
                    "Fournissez soit des jours sélectionnés, soit une période, pas les deux."
                )
            if self.type not in _ARRETS_TYPES_PRINCIPAUX and not self.est_conge_parental():
                raise ValueError(
                    "La saisie par période (du … au …) est réservée aux arrêts de "
                    "travail et au congé parental d'éducation."
                )
            if self.arret_type == "mi_temps_therapeutique":
                raise ValueError(
                    "Un mi-temps thérapeutique se saisit jour par jour "
                    "(le salarié travaille partiellement), pas par période."
                )
            if (self.date_fin - self.date_debut).days + 1 > _PERIODE_ARRET_MAX_JOURS:
                raise ValueError(
                    "Période de plus de 3 ans — vérifiez les dates saisies."
                    if self.est_conge_parental()
                    else "Période d'arrêt de plus de 3 ans — vérifiez les dates saisies."
                )
            # L'expansion calendaire vit ICI, à la frontière d'entrée : la
            # commande ne consomme qu'un seul contrat, selected_days, comme
            # toutes les autres origines de saisie (import DSN compris).
            self.selected_days = daterange_days(self.date_debut, self.date_fin)
        # « ni jours ni période » n'est PAS refusé ici : la commande le rejette
        # en ValueError → 400 « validation métier », contrat d'API historique
        # (cf. test_create_absence_request_empty_selected_days_returns_400).
        return self


class AbsenceArretUpdate(BaseModel):
    """Nature, type d'arrêt ou subrogation d'un arrêt déjà posé ; un champ absent ne change pas."""

    type: Optional[AbsenceType] = None
    arret_type: Optional[ArretType] = None
    subrogation_active: Optional[bool] = None


class AbsenceDateAccidentUpdate(BaseModel):
    """Date de l'accident ou de la première constatation d'un arrêt ; None la retire."""

    date_accident: Optional[date] = None


#: Types posables à plusieurs salariés : ceux que propose l'écran (un pont
#: payé en CP, des RTT, un sans solde). Les autres dépendent du salarié.
TYPES_POSE_GROUPEE = ("conge_paye", "rtt", "sans_solde")

#: Au plus par appel : chaque salarié passe par la création complète (soldes,
#: planning, notifications) ; 500 frôlaient le délai de 900 s du serveur.
MAX_SALARIES_POSE_GROUPEE = 200


class AbsenceRequestBulkCreate(AbsenceRequestCreate):
    """La même absence pour plusieurs salariés (RH) : un pont payé en CP posé
    à toute une équipe (séance du 04/12). Mêmes champs et mêmes contrôles que
    la création unitaire ; `employee_id` est ignoré, `employee_ids` le remplace."""

    employee_id: str = ""
    employee_ids: List[str]

    @field_validator("employee_ids", mode="after")
    @classmethod
    def identifiants_propres(cls, valeurs: List[str]) -> List[str]:
        """Sans identifiant vide ni doublon, dans l'ordre reçu."""
        propres: List[str] = []
        for valeur in valeurs:
            ident = str(valeur).strip()
            if ident and ident not in propres:
                propres.append(ident)
        return propres

    @model_validator(mode="after")
    def au_moins_un_salarie(self) -> "AbsenceRequestBulkCreate":
        if not self.employee_ids:
            raise ValueError("Choisissez au moins un salarié.")
        if len(self.employee_ids) > MAX_SALARIES_POSE_GROUPEE:
            raise ValueError(
                f"Au plus {MAX_SALARIES_POSE_GROUPEE} salariés à la fois "
                f"({len(self.employee_ids)} cochés) : posez le congé en plusieurs fois, "
                "par équipe par exemple."
            )
        return self

    @model_validator(mode="after")
    def type_propose_par_l_ecran(self) -> "AbsenceRequestBulkCreate":
        if self.type not in TYPES_POSE_GROUPEE:
            raise ValueError(
                "La pose pour plusieurs salariés est réservée aux congés payés, aux "
                "RTT et aux congés sans solde ; les autres absences se posent "
                "salarié par salarié."
            )
        if self.event_subtype:
            raise ValueError(
                "Un congé parental d'éducation se pose salarié par salarié."
            )
        return self


class AbsenceRequestModification(BaseModel):
    """Nouveaux jours d'un congé déjà saisi (RH). Le type et le salarié ne
    changent pas ; la nouvelle demande repasse par les contrôles de création."""

    selected_days: List[date]
    demi_journees: Optional[Dict[date, Literal["matin", "apres_midi"]]] = None
    heures_par_jour: Optional[Dict[date, float]] = None
    comment: str | None = None


class AbsenceRequestStatusUpdate(BaseModel):
    """Schéma pour la mise à jour du statut d'une demande."""

    status: AbsenceStatus
    subrogation_active: Optional[bool] = None


class ManagerApprovalRequest(BaseModel):
    """Validation ou refus par le manager (étape avant RH)."""

    approved: bool
    rejection_reason: str | None = None
