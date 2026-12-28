"""
Schémas Pydantic entrée API du module companies.

Définitions canoniques : settings, CRUD entreprise (create/update).
Comportement identique aux anciennes définitions (api/routers/company, api/routers/super_admin).
"""

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, EmailStr, Field, field_validator
from pydantic_core import PydanticCustomError

from app.modules.companies.domain.parametres_paie import (
    CLES_SETTINGS,
    valider_date_paiement,
    valider_annee_effectif,
    valider_compte_bancaire,
    valider_effectif,
    valider_jour_mise_a_disposition,
    valider_jour_solidarite,
    valider_taux_assurance_chomage,
)
from app.modules.payroll.engine.valorisation_conges import valider_valorisation_conges
from app.modules.payroll.engine.methode_retenue_absence import valider_methode_retenue_absence
from app.modules.schedules.domain.arrondi_pointages import valider_arrondi_pointages


# ----- Company settings (PATCH /api/company/settings) -----


class PublicHolidaysSettingsUpdate(BaseModel):
    """Jours fériés légaux chômés par l'entreprise."""

    observed_holiday_ids: Optional[List[str]] = Field(
        None,
        description="IDs des fériés légaux chômés (catalogue France métropolitaine).",
    )


class CompanySettingsUpdate(BaseModel):
    """
    Body pour PATCH /api/company/settings.
    Compatible avec le comportement actuel (dict avec medical_follow_up_enabled, etc.).
    """

    medical_follow_up_enabled: Optional[bool] = Field(
        None, description="Activation du module suivi médical"
    )
    public_holidays: Optional[PublicHolidaysSettingsUpdate] = Field(
        None, description="Jours fériés légaux observés au planning"
    )
    compensation_heures_entre_semaines: Optional[bool] = Field(
        None,
        description=(
            "Option société : les heures manquantes d'une semaine se compensent avec les "
            "heures supplémentaires des autres semaines de la fenêtre de paie, sans retenue. "
            "Choix explicite de l'entreprise ; la règle légale reste hebdomadaire."
        ),
    )
    model_config = {"extra": "allow"}

    @field_validator("public_holidays", mode="before")
    @classmethod
    def coerce_public_holidays(cls, value: Any) -> Any:
        if value is None or isinstance(value, PublicHolidaysSettingsUpdate):
            return value
        if isinstance(value, dict):
            return PublicHolidaysSettingsUpdate(**value)
        raise ValueError("public_holidays doit être un objet.")

    def to_settings_delta(self) -> Dict[str, Any]:
        """Retourne un dict des champs fournis (non-None) pour merge avec settings existants."""
        data = self.model_dump(exclude_none=True)
        if "public_holidays" in data and isinstance(data["public_holidays"], dict):
            ph = data["public_holidays"]
            if ph.get("observed_holiday_ids") is None and "observed_holiday_ids" in ph:
                data["public_holidays"] = {}
            elif not ph:
                data.pop("public_holidays", None)
        return data


# ----- CRUD entreprise (Super Admin) -----


class CompanyCreate(BaseModel):
    """Création d'une entreprise (sans admin)."""

    company_name: str
    siret: Optional[str] = None
    siren: Optional[str] = None
    email: Optional[EmailStr] = None
    phone: Optional[str] = None
    address: Optional[Dict[str, str]] = None
    logo_url: Optional[str] = None
    logo_scale: Optional[float] = 1.0


class CompanyCreateWithAdmin(BaseModel):
    """Création d'une entreprise avec un admin associé."""

    company_name: str
    siret: Optional[str] = None
    email: Optional[EmailStr] = None
    phone: Optional[str] = None
    logo_url: Optional[str] = None
    logo_scale: Optional[float] = 1.0
    admin_email: Optional[EmailStr] = None
    admin_password: Optional[str] = None
    admin_first_name: Optional[str] = None
    admin_last_name: Optional[str] = None


class CompanyDetailsUpdate(BaseModel):
    """Mise à jour administrative depuis Mon Entreprise (RH / admin)."""

    company_name: Optional[str] = None
    raison_sociale: Optional[str] = None
    siret: Optional[str] = None
    siren: Optional[str] = None
    code_naf: Optional[str] = None
    naf_ape: Optional[str] = None
    legal_form: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[EmailStr] = None
    website: Optional[str] = None
    urssaf_number: Optional[str] = None
    adresse_rue: Optional[str] = None
    adresse_code_postal: Optional[str] = None
    adresse_ville: Optional[str] = None
    nom_signataire_rh: Optional[str] = None
    qualite_signataire_rh: Optional[str] = None
    service_sante_travail_nom: Optional[str] = None
    service_sante_travail_adresse_rue: Optional[str] = None
    service_sante_travail_adresse_code_postal: Optional[str] = None
    service_sante_travail_adresse_ville: Optional[str] = None
    service_sante_travail_telephone: Optional[str] = None
    service_sante_travail_email: Optional[str] = None
    taux_at_mp: Optional[float] = None
    paie_jour_de_fin: Optional[int] = None
    paie_occurrence: Optional[int] = None
    dsn_sync_mode: Optional[str] = Field(
        None,
        description="external | native | transition — source paie pour alertes DSN",
    )
    effectif: Optional[int] = Field(
        None,
        description=(
            "Effectif retenu pour les seuils (11, 20, 50 salariés) de l'année "
            "`effectif_annee` : effectif moyen de l'année d'avant. Entier, 0 ou plus ; "
            "jamais vidé. Rangé dans settings.effectif_seuils, jamais dans la colonne."
        ),
    )
    effectif_annee: Optional[int] = Field(
        None,
        description="Année de l'effectif saisi ; absente, l'année en cours.",
    )
    taux_assurance_chomage: Optional[float] = Field(
        None,
        description=(
            "settings.taux_assurance_chomage : taux bonus-malus notifié par l'URSSAF, "
            "en %, entre 2,95 et 5. null retire la clé (taux normal du barème)."
        ),
    )
    date_paiement: Optional[str] = Field(
        None,
        description=(
            "settings.date_paiement : dernier_jour_du_mois | arrete_des_variables. "
            "null retire la clé (comportement historique)."
        ),
    )
    jour_solidarite: Optional[str] = Field(
        None,
        description=(
            "settings.jour_solidarite : date AAAA-MM-JJ de l'année en cours. "
            "null retire la clé (le moteur prend le lundi de Pentecôte)."
        ),
    )

    compte_bancaire: Optional[Dict[str, Any]] = Field(
        None,
        description=(
            "settings.compte_bancaire : {iban, bic, titulaire}, le compte qui débite "
            "les salaires (donneur d'ordre des remises SEPA). null retire la clé."
        ),
    )
    valorisation_conges: Optional[str] = Field(
        None,
        description=(
            "settings.valorisation_conges : plus_favorable | maintien | "
            "maintien_regularisation. Les deux maintiens paient le maintien chaque "
            "mois ; le dixième est comparé à la fin de la période et à la sortie "
            "(point à arbitrer, ou alerte de régularisation annuelle). null retire "
            "la clé (le plus favorable chaque mois)."
        ),
    )
    methode_retenue_absence: Optional[str] = Field(
        None,
        description=(
            "settings.methode_retenue_absence : taux_de_base (lissée : salaire ÷ "
            "151,67 h, au forfait ÷ 21,67 j) | horaire_reel (réelle : salaire ÷ heures "
            "ou jours ouvrés du mois). null retire la clé (lissée)."
        ),
    )
    arrondi_pointages: Optional[Dict[str, Any]] = Field(
        None,
        description=(
            "settings.arrondi_pointages : {actif, debuts, debuts_par_jour, pauses, "
            "seuil_retard, pas_depart, avance_en_heures_sup}. Arrondi des arrivées et des départs des relevés "
            "de pointage, à l'enregistrement de l'import. null retire la clé."
        ),
    )
    bulletins_mise_a_disposition_jour: Optional[int] = Field(
        None,
        description=(
            "settings.bulletins_mise_a_disposition_jour : 0 = les salariés voient "
            "leur bulletin dès sa validation, 1 à 28 = ce jour du mois suivant. "
            "null retire la clé (le 1er du mois suivant)."
        ),
    )

    @field_validator("valorisation_conges", mode="before")
    @classmethod
    def _valorisation_conges(cls, valeur: Any) -> Optional[str]:
        return _en_erreur_lisible(valider_valorisation_conges, valeur)

    @field_validator("methode_retenue_absence", mode="before")
    @classmethod
    def _methode_retenue_absence(cls, valeur: Any) -> Optional[str]:
        return _en_erreur_lisible(valider_methode_retenue_absence, valeur)

    @field_validator("arrondi_pointages", mode="before")
    @classmethod
    def _arrondi_pointages(cls, valeur: Any) -> Optional[Dict[str, Any]]:
        return _en_erreur_lisible(valider_arrondi_pointages, valeur)

    @field_validator("bulletins_mise_a_disposition_jour", mode="before")
    @classmethod
    def _mise_a_disposition(cls, valeur: Any) -> Optional[int]:
        return _en_erreur_lisible(valider_jour_mise_a_disposition, valeur)

    @field_validator("compte_bancaire", mode="before")
    @classmethod
    def _compte_bancaire(cls, valeur: Any) -> Optional[Dict[str, str]]:
        return _en_erreur_lisible(valider_compte_bancaire, valeur)

    @field_validator("effectif", mode="before")
    @classmethod
    def _effectif(cls, valeur: Any) -> int:
        return _en_erreur_lisible(valider_effectif, valeur)

    @field_validator("effectif_annee", mode="before")
    @classmethod
    def _effectif_annee(cls, valeur: Any) -> int:
        return _en_erreur_lisible(valider_annee_effectif, valeur)

    @field_validator("taux_assurance_chomage", mode="before")
    @classmethod
    def _taux_assurance_chomage(cls, valeur: Any) -> Optional[float]:
        return _en_erreur_lisible(valider_taux_assurance_chomage, valeur)

    @field_validator("date_paiement", mode="before")
    @classmethod
    def _date_paiement(cls, valeur: Any) -> Optional[str]:
        return _en_erreur_lisible(valider_date_paiement, valeur)

    @field_validator("jour_solidarite", mode="before")
    @classmethod
    def _jour_solidarite(cls, valeur: Any) -> Optional[str]:
        return _en_erreur_lisible(valider_jour_solidarite, valeur)

    def to_update_dict(self) -> Dict[str, Any]:
        """Champs fournis. Pour les réglages de settings, un null explicite est
        gardé : il demande le retrait de la clé."""
        data = self.model_dump(exclude_none=True, exclude=set(CLES_SETTINGS))
        for cle in CLES_SETTINGS:
            if cle in self.model_fields_set:
                data[cle] = getattr(self, cle)
        return data


def _en_erreur_lisible(valider: Any, valeur: Any) -> Any:
    """La phrase métier telle quelle dans le 422, sans le préfixe « Value error »."""
    try:
        return valider(valeur)
    except ValueError as exc:
        raise PydanticCustomError("parametre_paie_invalide", str(exc)) from None


class CompanyUpdate(BaseModel):
    """Mise à jour partielle d'une entreprise."""

    company_name: Optional[str] = None
    siret: Optional[str] = None
    siren: Optional[str] = None
    email: Optional[EmailStr] = None
    phone: Optional[str] = None
    address: Optional[Dict[str, str]] = None
    logo_url: Optional[str] = None
    logo_scale: Optional[float] = None
    is_active: Optional[bool] = None


# ----- Sociétés de test (POST /api/company/societes-de-test) -----


class SocieteDeTestCreation(BaseModel):
    """Nom saisi ; le serveur le fait précéder de « Test — »."""

    nom: str = Field(..., max_length=200, description="Nom de la société de test")
