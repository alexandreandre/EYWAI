"""Réglages DSN d'une société : lecture, corrections, reprise d'une DSN déposée."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Protocol

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from app.core.security import get_current_user
from app.modules.access_control.application.service import access_control_service
from app.modules.dsn_export.application import parametrage
from app.modules.dsn_export.infrastructure import settings_repository

#: Une DSN mensuelle d'une PME pèse quelques centaines de kilo-octets.
TAILLE_MAX_FICHIER = 20 * 1024 * 1024


class _Utilisateur(Protocol):
    id: str
    active_company_id: str | None

    def has_access_to_company(self, company_id: str) -> bool: ...


class ContactDeclarationIn(BaseModel):
    nom: str = ""
    telephone: str = ""
    email: str = ""
    code_destinataire: str = "01"


class ContratComplementaireIn(BaseModel):
    """Un contrat du bloc S21.G00.15 (les autres clés reprises d'une DSN sont gardées)."""

    model_config = {"extra": "allow"}

    reference: str = ""
    organisme: str = ""
    delegataire: str = ""
    nature: str = ""
    ordre: str = ""
    libelle: str = ""


class ParametrageDsnUpdate(BaseModel):
    emetteur_siren: Optional[str] = None
    emetteur_nic: Optional[str] = None
    emetteur_raison_sociale: Optional[str] = None
    emetteur_rue: Optional[str] = None
    emetteur_code_postal: Optional[str] = None
    emetteur_ville: Optional[str] = None
    contact_emetteur_nom: Optional[str] = None
    contact_emetteur_email: Optional[str] = None
    contact_emetteur_telephone: Optional[str] = None
    naf: Optional[str] = None
    idcc: Optional[str] = None
    contacts_declaration: Optional[List[ContactDeclarationIn]] = None
    urssaf_siret: Optional[str] = None
    urssaf_iban: Optional[str] = None
    urssaf_bic: Optional[str] = None
    organismes_complementaires: Optional[List[ContratComplementaireIn]] = None


class ParametrageDsnResponse(BaseModel):
    emetteur_siren: str = ""
    emetteur_nic: str = ""
    emetteur_raison_sociale: str = ""
    emetteur_rue: str = ""
    emetteur_code_postal: str = ""
    emetteur_ville: str = ""
    contact_emetteur_nom: str = ""
    contact_emetteur_email: str = ""
    contact_emetteur_telephone: str = ""
    naf: str = ""
    idcc: str = ""
    contacts_declaration: List[ContactDeclarationIn] = Field(default_factory=list)
    manques: List[str] = Field(default_factory=list)
    complet: bool = False
    urssaf_siret: Optional[str] = None
    urssaf_source: Optional[str] = None
    urssaf_iban: str = ""
    urssaf_bic: str = ""
    nombre_versements: int = 0
    nombre_organismes_complementaires: int = 0
    organismes_complementaires: List[Dict[str, Any]] = Field(default_factory=list)
    source: str = ""
    source_fichier: Optional[str] = None
    source_date: Optional[str] = None


router = APIRouter(prefix="/api/dsn-parametrage", tags=["DSN"])


def _societe_cible(company_id: Optional[str], user: _Utilisateur) -> str:
    cible = company_id or user.active_company_id
    if not cible:
        raise HTTPException(status_code=400, detail="company_id requis.")
    if not user.has_access_to_company(cible):
        raise HTTPException(status_code=403, detail="Accès non autorisé.")
    return cible


def _exiger_rh(user: _Utilisateur, company_id: str) -> None:
    if not access_control_service.can_access_company_as_rh(user, company_id):
        raise HTTPException(status_code=403, detail="Accès RH requis.")


def _societe(company_id: str) -> Dict[str, Any]:
    societe = settings_repository.charger_societe(company_id)
    if not societe:
        raise HTTPException(status_code=404, detail="Société introuvable.")
    return societe


def _charger(company_id: str):
    try:
        return settings_repository.charger(company_id)
    except settings_repository.ParametrageDsnIllisible as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("", response_model=ParametrageDsnResponse)
def lire_parametrage_dsn(
    company_id: Optional[str] = Query(None),
    current_user: _Utilisateur = Depends(get_current_user),
) -> ParametrageDsnResponse:
    cid = _societe_cible(company_id, current_user)
    _exiger_rh(current_user, cid)
    return ParametrageDsnResponse(**parametrage.resume(_societe(cid), _charger(cid)))


@router.put("", response_model=ParametrageDsnResponse)
def corriger_parametrage_dsn(
    body: ParametrageDsnUpdate,
    company_id: Optional[str] = Query(None),
    current_user: _Utilisateur = Depends(get_current_user),
) -> ParametrageDsnResponse:
    cid = _societe_cible(company_id, current_user)
    _exiger_rh(current_user, cid)
    societe = _societe(cid)
    modifications = body.model_dump(exclude_unset=True)
    modifie = parametrage.appliquer_modifications(_charger(cid), modifications)
    erreurs = parametrage.erreurs_de_saisie(modifie, modifications)
    if erreurs:
        raise HTTPException(status_code=422, detail=" ".join(erreurs))
    settings_repository.enregistrer(cid, modifie, updated_by=current_user.id)
    return ParametrageDsnResponse(**parametrage.resume(societe, modifie))


@router.post("/reprise", response_model=ParametrageDsnResponse)
async def reprendre_parametrage_dsn(
    file: UploadFile = File(...),
    company_id: Optional[str] = Query(None),
    current_user: _Utilisateur = Depends(get_current_user),
) -> ParametrageDsnResponse:
    cid = _societe_cible(company_id, current_user)
    _exiger_rh(current_user, cid)
    contenu = await file.read()
    if not contenu:
        raise HTTPException(status_code=400, detail="Fichier vide.")
    if len(contenu) > TAILLE_MAX_FICHIER:
        raise HTTPException(status_code=413, detail="Fichier trop volumineux pour une DSN.")
    societe = _societe(cid)
    try:
        repris = parametrage.reprendre(societe, contenu, fichier=file.filename or "")
    except parametrage.RepriseRefusee as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    fusion = parametrage.fusionner_reprise(_charger(cid), repris)
    settings_repository.enregistrer(cid, fusion, updated_by=current_user.id)
    return ParametrageDsnResponse(**parametrage.resume(societe, fusion))


class FicheOcResponse(BaseModel):
    contrats: List[Dict[str, Any]] = Field(default_factory=list)
    lignes: List[Dict[str, Any]] = Field(default_factory=list)
    pages: int = 0
    avertissements: List[str] = Field(default_factory=list)


@router.post("/fiche-oc", response_model=FicheOcResponse)
async def lire_fiche_parametrage_oc(
    file: UploadFile = File(...),
    company_id: Optional[str] = Query(None),
    current_user: _Utilisateur = Depends(get_current_user),
) -> FicheOcResponse:
    """Lit une fiche de paramétrage d'organisme (PDF, JPG, PNG) : la proposition seule,
    rien n'est écrit (lot OC du 26/12/2026)."""
    from app.modules.dsn_export.application.lecture_fiche_oc import (
        LectureFicheImpossible,
        lire_fiche_oc,
    )

    cid = _societe_cible(company_id, current_user)
    _exiger_rh(current_user, cid)
    contenu = await file.read()
    if not contenu:
        raise HTTPException(status_code=400, detail="Fichier vide.")
    if len(contenu) > TAILLE_MAX_FICHIER:
        raise HTTPException(status_code=413, detail="Fichier trop volumineux.")
    try:
        return FicheOcResponse(**lire_fiche_oc(contenu, file.filename or "fiche.pdf"))
    except LectureFicheImpossible as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
