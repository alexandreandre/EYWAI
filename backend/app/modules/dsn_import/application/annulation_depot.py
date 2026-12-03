"""Annuler un dépôt de DSN (lot V2, décision d'Alexandre du 02/12/2026).

La RH du client et les experts-comptables essaient l'import DSN dans une société
vide : le dépôt la remplit (identité, salariés et comptes, soldes d'ouverture,
bascule, totaux DSN, absences, sorties). « Annuler ce dépôt » la remet telle
qu'avant, pour recommencer autant de fois qu'il le faut, seul, depuis l'écran.

Ce qui s'annule : un lot qui a rempli une société vierge (`societe_vierge.py`) et
dont Martine a pris la photo à la validation (`CLE_PHOTO` dans le résumé du lot :
les colonnes d'identité de la société et, table par table, les lignes qu'elle
avait déjà ; une photo incomplète refuse la validation). L'annulation retire
tout le reste. Les salariés retirés sont ceux du lot, d'après ses éléments :
un autre salarié apparu depuis (créé à la main, il a aussi une adresse technique)
refuse l'annulation, et le refus le nomme. Lot sans photo (validé avant le
02/12), lot qui n'a pas rempli une société vierge, dépôt suivi d'un autre :
refus, avec la raison et, s'il y a lieu, l'ordre dans lequel défaire.

Jamais une vraie paie : refus si la société a un bulletin validé ou remis (un
bulletin remis est un document du salarié), une DSN préparée ou envoyée (une
déclaration faite ne s'efface pas), une saisie du mois, une avance ou un
acompte, une saisie sur salaire ou un prêt. Les bulletins en brouillon des
salariés du dépôt, eux, partent avec eux (décision du 02/12 au soir) : l'aperçu
les annonce. La garde, et celle des bulletins en cours de calcul, est refaite
juste avant le retrait des brouillons et avant chaque essai de retrait des
fiches (un bulletin part avec sa fiche : clé en cascade). Dans une société de
test (`companies.societe_de_test`), un refus propose « Réinitialiser cette
société de test » (`reinitialisation.py`). Seuls les
comptes des salariés du lot (adresse technique @dsn-import.eywai.fr) sont
supprimés ; les accès et droits des autres comptes restent, et une équipe qui
porte leurs droits aussi.

Ordre : tout est lu avant d'écrire (lignes à retirer, chemins des fichiers) ;
puis les fiches, la garde de paie et des verrous de génération juste avant ; le
reste des lignes de la société (clés étrangères par essais successifs) ; la
reprise de la paie ; les fichiers (stockage, cumuls écrits sur le disque du
conteneur) ; accès, profils et comptes du lot ; l'identité de la société. Le lot
passe « en cours » par une écriture conditionnelle (une seconde annulation
simultanée est refusée) et « annulé » en tout dernier. Une annulation arrêtée en
route dit ce qu'elle a déjà retiré, et « Relancer » finit le travail ; un lot
annulé ne se valide plus (`refuser_un_lot_annule`).

Décision d'Alexandre (02/12) : la société revient à son état d'avant le dépôt,
réglages créés après compris ; l'aperçu l'annonce en clair, sans nom de table.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from app.core.logging import get_logger
from app.modules.dsn_import.application.cumuls import delete_cumuls_file
from app.modules.dsn_import.application.perimetre import PerimetreImport, lot_visible
from app.modules.dsn_import.application.societe_vierge import CHAMPS_D_IDENTITE
from app.modules.dsn_import.infrastructure import repository as repo
from app.modules.dsn_import.infrastructure.tables_de_la_societe import (
    DONNEES_DE_LA_DSN,
    LIBELLES_CREES_APRES,
    TABLES_DE_LA_SOCIETE,
    TABLES_DES_SALARIES_DU_DEPOT,
    TABLES_SANS_ID,
)
from app.modules.employees.domain.rules import DSN_IMPORT_AUTH_EMAIL_DOMAIN

logger = get_logger("modules.dsn_import.annulation_depot")

#: Clé du résumé du lot : l'état de la société avant le dépôt.
CLE_PHOTO = "photo_avant_depot"
#: Clé du résumé du lot : l'annulation (en cours, interrompue, faite).
CLE_ANNULATION = "annulation"

EN_COURS = "en_cours"
INTERROMPUE = "interrompue"
FAITE = "faite"

DOMAINE_IMPORT = f"@{DSN_IMPORT_AUTH_EMAIL_DOMAIN}"

#: Les colonnes de `companies` que le dépôt réécrit (`commit.py` : identité de la
#: DSN, champs de paie, convention, réglages DSN, mode de synchronisation).
COLONNES_PHOTO = (*CHAMPS_D_IDENTITE, "idcc", "settings", "dsn_sync_mode")

#: Jamais vidées par l'annulation : la paie (les gardes refusent avant), les comptes
#: et leurs droits (traités compte par compte), la trace, la société elle-même. La
#: bascule a son étape à elle.
TABLES_JAMAIS_VIDEES = frozenset(
    {
        *repo.TABLES_DE_PAIE,
        "salary_advance_payments",
        "companies",
        "user_company_accesses",
        "profiles",
        "user_permissions",
        "user_permission_targets",
        "user_permission_targets_legacy_pre_scopes",
        "user_permission_team_scopes",
        "role_templates",
        "audit_logs",
        "support_tickets",
    }
)
BASCULE = "company_payroll_takeover"
FICHES = "employees"
EQUIPES = "teams"

#: Tables sans `company_id` qui suivent un salarié retiré (filet ; la base les
#: retire déjà avec la fiche).
TABLES_PAR_SALARIE = ("employee_mutuelle_types", "participation_campaign_advances")

#: Les dossiers de stockage d'un salarié (`{société}/{salarié}`), comme à la
#: suppression d'une fiche (`employees/application/deletion_cleanup.py`).
BUCKETS_DU_SALARIE = ("creation_compte", "contracts", "piece_identite", "payslips")
#: Documents rangés par ligne : (table, colonnes du chemin, bucket). Lus avant toute
#: écriture : une fiche retirée emporte les lignes qui les nomment.
DOCUMENTS_PAR_LIGNE = (
    ("exit_documents", ("storage_path",), "exit_documents"),
    ("employee_documents", ("storage_path",), "exit_documents"),
    ("generated_documents", ("file_url", "docx_file_url"), "generated_documents"),
    ("absence_requests", ("attachment_url",), "leave_attachments"),
    ("absence_request_justificatifs", ("storage_path",), "leave_attachments"),
    ("salary_certificates", ("storage_path",), "salary_certificates"),
    ("contracts", ("file_path",), "contracts"),
    ("expense_reports", ("receipt_url",), "expense_receipts"),
)

#: Une annulation « en cours » plus vieille que ça s'est arrêtée sans le dire.
DUREE_MAX_EN_COURS = timedelta(minutes=15)
#: Une validation « en cours » plus vieille que ça s'est arrêtée sans finir.
DUREE_MAX_VALIDATION = timedelta(minutes=30)
#: Essais successifs du retrait des lignes (ordre des clés étrangères).
ESSAIS = 10
#: Lectures de tables menées en même temps (photo, inventaire).
LECTURES_SIMULTANEES = 8

_PARIS = ZoneInfo("Europe/Paris")

MESSAGES_DE_PAIE = {
    "payslips": "La société a déjà {n} bulletin(s) de paie validé(s) ou remis dans Martine",
    "dsn_transmissions": "Une DSN a été préparée ou envoyée depuis Martine pour cette société",
    "monthly_inputs": "Des saisies du mois ({n}) ont été faites pour cette société",
    "salary_advances": "Des avances ou acomptes ({n}) sont enregistrés pour cette société",
    "salary_seizures": "Des saisies sur salaire ({n}) sont enregistrées pour cette société",
    "employee_loans": "Des prêts aux salariés ({n}) sont enregistrés pour cette société",
}

RAISON_SANS_PHOTO = (
    "Ce dépôt a été validé avant le 02/12, sans l'état d'avant de la société : Martine ne "
    "sait pas l'annuler depuis l'écran. Contactez l'équipe Martine."
)
RAISON_SANS_ETAT_D_AVANT = (
    "Martine n'a pas l'état d'avant de la société pour ce dépôt (arrêté avant de le prendre) : "
    "il ne s'annule pas depuis l'écran. Contactez l'équipe Martine."
)
RAISON_PAS_VIERGE = (
    "Ce dépôt n'a pas rempli une société vide : Martine ne sait l'annuler que dans ce cas. "
    "Une société créée ou mise à jour par un dépôt ne se défait pas d'ici."
)


class AnnulationRefusee(Exception):
    """Refus, avec la phrase à montrer. Rien n'est retiré, sauf s'il survient en
    route : la phrase dit alors ce qui l'a déjà été."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class AnnulationInterrompue(Exception):
    """Une étape a échoué après le début : la phrase dit où, et qu'on peut relancer."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class LotAnnule(ValueError):
    """Un lot annulé (ou en cours d'annulation) ne se valide plus."""


class PhotoIncomplete(RuntimeError):
    """La photo d'avant le dépôt n'a pas pu être prise en entier : pas de dépôt."""

    def __init__(self, tables: List[str]) -> None:
        super().__init__(", ".join(tables))
        self.tables = tables


# --- Le lot ---------------------------------------------------------------------


def _maintenant() -> datetime:
    return datetime.now(timezone.utc)


def _instant(iso: Any) -> Optional[datetime]:
    try:
        instant = datetime.fromisoformat(str(iso))
    except (TypeError, ValueError):
        return None
    return instant if instant.tzinfo else instant.replace(tzinfo=timezone.utc)


def _date_en_clair(iso: Any) -> str:
    instant = _instant(iso)
    return instant.astimezone(_PARIS).strftime("%d/%m/%Y à %Hh%M") if instant else ""


def annulation_du_lot(batch: Mapping[str, Any] | None) -> Dict[str, Any]:
    annulation = ((batch or {}).get("summary") or {}).get(CLE_ANNULATION)
    return dict(annulation) if isinstance(annulation, Mapping) else {}


def lot_annule(batch: Mapping[str, Any] | None) -> bool:
    return annulation_du_lot(batch).get("etat") == FAITE


#: Ce que l'étape en cours a pu retirer en partie quand le serveur s'est arrêté.
EN_PARTIE = {
    "lignes": "une partie des salariés du dépôt et de leurs données",
    "bascule": "peut-être la reprise de la paie",
    "fichiers": "une partie des fichiers du dépôt",
    "comptes": "une partie des comptes salariés du dépôt",
    "identite": "peut-être l'identité de la société",
}


def etat_de_l_annulation(annulation: Mapping[str, Any]) -> Optional[str]:
    """FAITE, EN_COURS, INTERROMPUE ou None. Un « en cours » de plus de 15 minutes
    est une annulation interrompue (serveur arrêté en route)."""
    etat = annulation.get("etat")
    if etat == EN_COURS:
        debut = _instant(annulation.get("depuis") or annulation.get("debut"))
        if debut is None or _maintenant() - debut >= DUREE_MAX_EN_COURS:
            return INTERROMPUE
    return etat or None


def deja_retire_du_lot(annulation: Mapping[str, Any]) -> List[str]:
    """Ce qu'une annulation arrêtée a déjà retiré ; pour un « en cours » abandonné,
    l'étape où elle s'est arrêtée compte comme commencée."""
    if etat_de_l_annulation(annulation) != INTERROMPUE:
        return []
    deja = list(annulation.get("deja_retire") or [])
    if annulation.get("etat") == EN_COURS and EN_PARTIE.get(annulation.get("etape") or ""):
        deja.append(EN_PARTIE[annulation["etape"]])
    return deja


def phrase_en_suspens(batch: Mapping[str, Any]) -> Optional[str]:
    """Pour l'historique et l'aperçu : une annulation en cours, ou arrêtée sans finir."""
    annulation = annulation_du_lot(batch)
    etat = etat_de_l_annulation(annulation)
    if etat == EN_COURS:
        return "Annulation en cours…"
    if etat != INTERROMPUE:
        return None
    if annulation.get("etat") == INTERROMPUE and annulation.get("message"):
        return str(annulation["message"])
    deja = deja_retire_du_lot(annulation)
    return (
        "L'annulation s'est arrêtée sans finir (serveur interrompu)"
        + (f" : elle a déjà retiré {liste_en_clair(deja)}" if deja else "")
        + ". Relancez « Annuler ce dépôt » pour finir le travail."
    )


def refuser_un_lot_annule(batch: Mapping[str, Any] | None) -> None:
    """Un lot annulé, ou dont l'annulation a commencé, ne se revalide pas : ce
    qu'il a créé est retiré, ou en train de l'être. Lève `LotAnnule`."""
    etat = annulation_du_lot(batch).get("etat")
    if etat == FAITE:
        quand = _date_en_clair(annulation_du_lot(batch).get("le"))
        raise LotAnnule(
            f"Ce dépôt a été annulé{f' le {quand}' if quand else ''} : il ne se valide plus. "
            "Déposez de nouveau les fichiers."
        )
    if etat in (EN_COURS, INTERROMPUE):
        raise LotAnnule(
            "L'annulation de ce dépôt a commencé : il ne se valide plus. Terminez l'annulation, "
            "puis déposez de nouveau les fichiers."
        )


def photo_du_lot(batch: Mapping[str, Any] | None) -> Optional[Dict[str, Any]]:
    photo = ((batch or {}).get("summary") or {}).get(CLE_PHOTO)
    return dict(photo) if isinstance(photo, Mapping) and photo.get("company_id") else None


def societe_du_depot(batch: Mapping[str, Any] | None) -> Optional[str]:
    """La société vierge que ce lot a remplie, ou None."""
    summary = (batch or {}).get("summary") or {}
    remplie = (summary.get("commit_report") or {}).get("societe_remplie") or {}
    if isinstance(remplie, Mapping) and remplie.get("company_id"):
        return str(remplie["company_id"])
    photo = photo_du_lot(batch)
    return str(photo["company_id"]) if photo else None


def societes_ecrites(batch: Mapping[str, Any]) -> set[str]:
    """Les sociétés où un lot validé a écrit."""
    summary = batch.get("summary") or {}
    rapport = summary.get("commit_report") or {}
    ids = {
        summary.get("target_company_id"),
        rapport.get("target_company_id"),
        (rapport.get("societe_remplie") or {}).get("company_id"),
        *((rapport.get("companies") or {}).values()),
    }
    if photo_du_lot(batch):
        ids.add(photo_du_lot(batch)["company_id"])
    # Une société de test réinitialisée depuis : ce lot n'y compte plus.
    reinitialisees = {str(c) for c in summary.get("societes_reinitialisees") or []}
    return {str(i) for i in ids if i} - reinitialisees


def _validation_bloquee(batch: Mapping[str, Any]) -> bool:
    """Une validation restée « en cours » sans écrire depuis 30 minutes s'est arrêtée."""
    if batch.get("status") != "committing":
        return False
    instant = _instant(batch.get("updated_at") or batch.get("created_at"))
    return instant is not None and _maintenant() - instant >= DUREE_MAX_VALIDATION


def _raison_du_lot(batch: Mapping[str, Any]) -> Optional[str]:
    """Ce que le lot seul dit de son annulation (sans lire la base) : None s'il
    s'annule, sinon la raison."""
    annulation = annulation_du_lot(batch)
    etat = etat_de_l_annulation(annulation)
    if etat == FAITE:
        quand = _date_en_clair(annulation.get("le"))
        return f"Ce dépôt est déjà annulé{f' (le {quand})' if quand else ''}."
    if etat == EN_COURS:
        return (
            "L'annulation de ce dépôt est déjà en cours : patientez une minute, puis "
            "rouvrez l'historique."
        )
    statut = batch.get("status")
    if statut == "committing" and not _validation_bloquee(batch):
        return "La validation de ce dépôt est en cours : attendez qu'elle finisse."
    if statut not in ("committed", "failed", "committing"):
        return "Ce dépôt n'a rien écrit dans Martine (aperçu non validé) : rien à annuler."
    if photo_du_lot(batch) is None:
        if statut != "committed":
            return RAISON_SANS_ETAT_D_AVANT
        return RAISON_SANS_PHOTO if societe_du_depot(batch) else RAISON_PAS_VIERGE
    return None


def _date_de_validation(batch: Mapping[str, Any]) -> Optional[datetime]:
    """Quand le lot a été validé (`valide_le`, posé à la fin de la validation) ;
    à défaut, son dépôt."""
    summary = batch.get("summary") or {}
    return _instant(summary.get("valide_le")) or _instant(batch.get("created_at"))


def _ne_compte_plus(batch: Mapping[str, Any]) -> bool:
    """Un lot annulé, ou dont l'annulation a déjà rendu l'identité de la société, ne
    compte plus dans l'ordre des dépôts."""
    annulation = annulation_du_lot(batch)
    return annulation.get("etat") == FAITE or bool(annulation.get("identite_rendue"))


def _plus_recents(batch: Mapping[str, Any], lots: Iterable[Mapping[str, Any]]) -> List[Mapping[str, Any]]:
    """Les lots validés après celui-ci (date de validation) dans sa société."""
    societe = societe_du_depot(batch)
    valide = _date_de_validation(batch)
    return sorted(
        (
            l
            for l in lots
            if str(l.get("id")) != str(batch.get("id"))
            and l.get("status") == "committed"
            and not _ne_compte_plus(l)
            and societe in societes_ecrites(l)
            and (valide is None or (_date_de_validation(l) or valide) > valide)
        ),
        key=lambda l: _date_de_validation(l) or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )


def _raison_d_ordre(batch: Mapping[str, Any], lots: List[Mapping[str, Any]]) -> Optional[str]:
    """Seul le dernier dépôt d'une société s'annule : l'ordre dans lequel défaire."""
    recents = _plus_recents(batch, lots)
    if not recents:
        return None
    dernier = recents[0]
    validation = _date_de_validation(dernier)
    quand = _date_en_clair(validation.isoformat() if validation else None) or "plus récent"
    raison_du_dernier = _raison_du_lot(dernier) or _raison_d_ordre(dernier, lots)
    mensuel = ((dernier.get("summary") or {}).get("import_mode") or "") == "monthly"
    quel = "Un dépôt mensuel" if mensuel else "Un autre dépôt"
    if raison_du_dernier and photo_du_lot(dernier) is None:
        # Le cas des deux dépôts : la société vierge remplie, puis un dépôt ordinaire
        # (mensuel le plus souvent) dans la société remplie. Ce dernier ne s'annule pas.
        return (
            f"{quel} (validé le {quand}) a suivi celui-ci dans la même société. Martine ne sait "
            "pas annuler ce second dépôt, et seul le dernier dépôt d'une société s'annule : "
            "celui-ci ne s'annule donc plus depuis l'écran. Contactez l'équipe Martine."
        )
    debut = f"{quel} (validé le {quand}) a suivi celui-ci dans la même société : seul le dernier dépôt s'annule."
    if raison_du_dernier:
        return f"{debut} Celui du {quand} ne s'annule pas depuis l'écran ({raison_du_dernier.rstrip('.')})."
    return f"{debut} Annulez d'abord celui du {quand}, puis celui-ci."


def annulabilite(
    batch: Mapping[str, Any], lots: Iterable[Mapping[str, Any]] = ()
) -> tuple[bool, Optional[str]]:
    """Pour l'historique, sans lire la base : le bouton s'affiche-t-il, et sinon
    pourquoi (None : rien à dire, un aperçu par exemple). Le dialogue refait
    l'examen complet (paie, salariés, comptes) avant d'annuler."""
    if (
        lot_annule(batch)
        or batch.get("status") in ("previewed", "parsed")
        or (batch.get("status") == "failed" and photo_du_lot(batch) is None)
    ):
        return False, None  # l'historique dit déjà « Annulé », « Non importé » ou « Échec »
    raison = _raison_du_lot(batch)
    if raison in (RAISON_SANS_PHOTO, RAISON_SANS_ETAT_D_AVANT, RAISON_PAS_VIERGE):
        # Un ancien dépôt, ou un dépôt ordinaire (pas dans une société vierge) : rien
        # à dire dans l'historique, il ne s'annule simplement pas.
        return False, None
    raison = raison or _raison_d_ordre(batch, list(lots))
    return raison is None, raison


def _lot(batch_id: str, perimetre: Optional[PerimetreImport]) -> Dict[str, Any]:
    """Le lot, s'il est visible de ce périmètre ; sinon `LookupError` (même réponse
    qu'un lot inexistant). Une lecture impossible refuse : rien n'est écrit."""
    restreint = perimetre if perimetre is not None and not perimetre.super_admin else None
    try:
        batch = repo.lire_le_lot(batch_id)
    except Exception:  # noqa: BLE001
        logger.exception("Lot %s illisible", batch_id)
        raise AnnulationRefusee(
            "Martine n'a pas pu lire ce dépôt : rien n'a été retiré. Recommencez dans quelques minutes."
        ) from None
    if not batch or not lot_visible(batch, restreint):
        raise LookupError("Dépôt introuvable")
    return batch


def _marquer(batch_id: str, annulation: Optional[Dict[str, Any]], **champs: Any) -> None:
    """N'écrit que la clé `annulation` du résumé (None : la retire), sur une relecture
    stricte du lot, par une écriture conditionnelle : le reste du résumé (photo,
    rapport de validation) n'est jamais écrasé par une lecture ratée."""
    for _ in range(3):
        lot = repo.lire_le_lot(batch_id)
        if not lot:
            raise LookupError("Dépôt introuvable")
        summary = dict(lot.get("summary") or {})
        if annulation is None:
            summary.pop(CLE_ANNULATION, None)
        else:
            summary[CLE_ANNULATION] = annulation
        if repo.maj_du_lot_si_inchange(batch_id, {"summary": summary, **champs}, lot.get("updated_at")):
            return
    raise RuntimeError("le dépôt change sans cesse : marque non écrite")


def _commencer(batch: Mapping[str, Any], annulation: Dict[str, Any]) -> None:
    """Passe le lot « en cours » seulement s'il n'a pas changé depuis l'examen :
    une seconde annulation lancée au même moment est refusée."""
    summary = {**(batch.get("summary") or {}), CLE_ANNULATION: annulation}
    if not repo.maj_du_lot_si_inchange(str(batch["id"]), {"summary": summary}, batch.get("updated_at")):
        raise AnnulationRefusee(
            "Une autre annulation de ce dépôt vient de commencer : celle-ci n'a rien retiré. "
            "Rouvrez l'historique dans une minute."
        )


# --- La photo, prise à la validation --------------------------------------------


def tables_photographiees() -> List[str]:
    return [t for t in TABLES_DE_LA_SOCIETE if t not in TABLES_JAMAIS_VIDEES]


def _lire_les_tables(company_id: str, tables: List[str]) -> Dict[str, Any]:
    """Table par table, les identifiants des lignes de la société (le nombre pour
    une table sans `id`). Huit lectures à la fois (150 l'une après l'autre
    prenaient 27 s depuis un poste) ; une table illisible est relue une fois,
    puis `PhotoIncomplete`."""

    def lire(table: str) -> Any:
        try:
            if table in TABLES_SANS_ID:
                return repo.nombre_de_lignes(table, company_id)
            return repo.ids_des_lignes(table, company_id)
        except Exception as exc:  # noqa: BLE001 - rendue, pas levée
            return exc

    with ThreadPoolExecutor(max_workers=LECTURES_SIMULTANEES) as lecteurs:
        lues = dict(zip(tables, lecteurs.map(lire, tables)))
    for table in [t for t, lu in lues.items() if isinstance(lu, Exception)]:
        logger.warning("Table %s illisible (%s) : relue", table, lues[table])
        lues[table] = lire(table)
    illisibles = sorted(t for t, lu in lues.items() if isinstance(lu, Exception))
    if illisibles:
        raise PhotoIncomplete(illisibles)
    return lues


def prendre_la_photo(company_id: str, societe: Mapping[str, Any], *, vierge: bool) -> Dict[str, Any]:
    """L'état de la société avant le dépôt : son identité, et table par table les
    lignes qu'elle avait déjà (identifiants ; nombre pour une table sans `id`).
    Lève `PhotoIncomplete` si une table reste illisible."""
    lignes: Dict[str, List[str]] = {}
    sans_id: Dict[str, int] = {}
    tables = tables_photographiees()
    for table, lu in _lire_les_tables(company_id, tables).items():
        if table in TABLES_SANS_ID:
            if lu:
                sans_id[table] = int(lu)
        elif lu:
            lignes[table] = list(lu)
    return {
        "version": 1,
        "company_id": str(company_id),
        "prise_le": _maintenant().isoformat(),
        "vierge": bool(vierge),
        "identite": {c: societe.get(c) for c in COLONNES_PHOTO if c in societe},
        "lignes": lignes,
        "sans_id": sans_id,
        "tables_lues": tables,
    }


# --- L'examen : peut-on annuler, et qu'est-ce qui sera retiré -------------------


@dataclass
class Examen:
    batch: Dict[str, Any]
    refus: Optional[str] = None
    company_id: Optional[str] = None
    societe: Dict[str, Any] = field(default_factory=dict)
    photo: Optional[Dict[str, Any]] = None
    salaries: List[Dict[str, Any]] = field(default_factory=list)
    ids_de_la_societe: List[str] = field(default_factory=list)
    comptes: List[str] = field(default_factory=list)
    acces_gardes: int = 0
    nom_avant: Optional[str] = None
    lignes: Dict[str, Optional[List[str]]] = field(default_factory=dict)
    decompte: Dict[str, int] = field(default_factory=dict)
    laissees: List[str] = field(default_factory=list)
    equipes_gardees: List[str] = field(default_factory=list)
    #: Comptes du lot qui ont un accès à une autre société : gardés (accès retiré ici).
    comptes_ailleurs: List[str] = field(default_factory=list)
    #: Ce qu'une annulation arrêtée en route a déjà retiré (marque « interrompue »).
    deja_retire: List[str] = field(default_factory=list)
    #: Les bulletins en brouillon des salariés du dépôt : retirés avec eux.
    brouillons: List[str] = field(default_factory=list)
    #: Refus dans une société de test : « Réinitialiser » est proposé.
    reinitialisable: bool = False

    def refuser(self, message: str) -> "Examen":
        self.refus = suite_d_une_annulation_arretee(message, self.deja_retire)
        return self


def liste_en_clair(elements: List[str]) -> str:
    elements = [e for e in elements if e]
    if len(elements) <= 1:
        return "".join(elements)
    return ", ".join(elements[:-1]) + " et " + elements[-1]


def suite_d_une_annulation_arretee(message: str, deja_retire: List[str]) -> str:
    """Un lot dont l'annulation s'est arrêtée en route : jamais « rien n'a été
    retiré » ; on dit ce qui l'a été, et que « Relancer » finit le travail."""
    if not deja_retire:
        return message
    message = re.sub(r"\s*:\s*rien n'a été retiré\.", ".", message)
    message = re.sub(r"\s*Rien n'a été retiré\.", "", message).strip()
    return (
        f"{message} Cette annulation a déjà retiré {liste_en_clair(deja_retire)} : relancez "
        "« Annuler ce dépôt » pour finir le travail."
    )


def _rien_n_est_retire(phrase: str) -> str:
    return f"{phrase} : on ne défait jamais une paie. Rien n'a été retiré."


def _salaries_du_lot(batch_id: str) -> set[str]:
    """Les fiches que le lot a créées ou reconnues, d'après ses éléments validés.
    Lecture stricte : une lecture ratée lève (jamais « tous créés à la main »)."""
    return {
        str(i.get("target_id"))
        for i in repo.elements_du_lot(batch_id)
        if i.get("item_type") == "employee" and i.get("target_id") and i.get("status") in ("committed", "failed")
    }


def _nom(salarie: Mapping[str, Any]) -> str:
    return f"{salarie.get('first_name') or ''} {salarie.get('last_name') or ''}".strip() or "sans nom"


def _initiales(salarie: Mapping[str, Any]) -> str:
    return "".join(str(salarie.get(k) or "?")[:1].upper() for k in ("first_name", "last_name"))


def _est_un_compte_de_l_import(email: Optional[str]) -> bool:
    return str(email or "").strip().lower().endswith(DOMAINE_IMPORT)


#: Ajouté au refus d'une annulation dans une société de test.
PROPOSE_DE_REINITIALISER = (
    "C'est une société de test : « Réinitialiser cette société de test », sur la page "
    "Importer des DSN, la remet entièrement à vide (bulletins et DSN de test compris)."
)


def est_une_societe_de_test(societe: Optional[Mapping[str, Any]]) -> bool:
    """La marque des sociétés de test (`companies.societe_de_test`)."""
    return bool((societe or {}).get("societe_de_test"))


def examiner(
    batch: Dict[str, Any], perimetre: Optional[PerimetreImport] = None, *, inventaire: bool = True
) -> Examen:
    """Ce que l'annulation de ce lot retirerait, ou pourquoi elle est refusée ;
    dans une société de test, un refus propose « Réinitialiser ». Lecture seule."""
    examen = _examiner(batch, perimetre, inventaire=inventaire)
    if examen.refus:
        cid = examen.company_id or societe_du_depot(batch)
        societe = examen.societe or (repo.find_company_by_id(cid) if cid else None)
        if est_une_societe_de_test(societe):
            examen.reinitialisable = True
            examen.refus = f"{examen.refus} {PROPOSE_DE_REINITIALISER}"
    return examen


def _examiner(
    batch: Dict[str, Any], perimetre: Optional[PerimetreImport] = None, *, inventaire: bool = True
) -> Examen:
    examen = Examen(batch=batch)
    annulation = annulation_du_lot(batch)
    examen.deja_retire = deja_retire_du_lot(annulation)
    raison = _raison_du_lot(batch)
    if raison:
        return examen.refuser(raison)
    photo = photo_du_lot(batch)
    examen.photo = photo
    company_id = str(photo["company_id"]) if photo else None
    restreint = perimetre if perimetre is not None and not perimetre.super_admin else None
    if restreint is not None and not restreint.couvre(company_id):
        raise LookupError("Dépôt introuvable")
    examen.company_id = company_id
    societe = repo.find_company_by_id(company_id)
    if not societe:
        return examen.refuser("La société de ce dépôt est introuvable dans Martine. Rien n'a été retiré.")
    examen.societe = dict(societe)
    if photo.get("vierge") is False:
        return examen.refuser(
            "La société n'était pas vide avant ce dépôt : Martine ne sait pas séparer ce que "
            "le dépôt a créé de ce qu'elle avait déjà. Rien n'a été retiré."
        )

    refus_de_paie = _garde_de_paie(company_id)
    if refus_de_paie:
        return examen.refuser(refus_de_paie)

    lot_id = str(batch.get("id") or "")
    try:
        valides = repo.lots_valides_et_leurs_societes(limit=500)
    except Exception:  # noqa: BLE001 - une garde illisible ferme
        logger.exception("Lots validés illisibles")
        return examen.refuser(
            "Martine n'a pas pu lire les autres dépôts de la société : rien n'a été retiré. "
            "Recommencez dans quelques minutes."
        )
    valides = [{**l, "status": "committed"} for l in valides]
    ordre = _raison_d_ordre(batch, valides)
    if ordre:
        return examen.refuser(ordre + " Rien n'a été retiré.")
    plus_anciens = [
        l
        for l in valides
        if str(l.get("id")) != lot_id and not _ne_compte_plus(l) and company_id in societes_ecrites(l)
    ]
    if plus_anciens:
        validation = _date_de_validation(plus_anciens[0])
        quand = _date_en_clair(validation.isoformat() if validation else None)
        return examen.refuser(
            f"Un dépôt plus ancien{f' (validé le {quand})' if quand else ''} a aussi écrit dans "
            "cette société : Martine ne sait pas séparer ce que chacun a créé. Rien n'a été retiré."
        )

    examen.nom_avant = str((photo.get("identite") or {}).get("company_name") or "") or None
    if not examen.nom_avant:
        return examen.refuser(
            "Martine ne connaît pas le nom de la société avant ce dépôt : rien n'a été retiré."
        )

    try:
        salaries = repo.salaries_de_la_societe(company_id)
        acces = repo.acces_de_la_societe(company_id)
        du_lot = _salaries_du_lot(lot_id)
    except Exception:  # noqa: BLE001
        logger.exception("Salariés ou éléments du lot de %s illisibles", company_id)
        return examen.refuser(
            "Martine n'a pas pu lire les salariés de la société ou ceux du dépôt : rien n'a été "
            "retiré. Recommencez dans quelques minutes."
        )
    examen.ids_de_la_societe = [str(s["id"]) for s in salaries if s.get("id")]
    deja_la = set((photo.get("lignes") or {}).get(FICHES) or [])
    nouveaux = [s for s in salaries if str(s.get("id")) not in deja_la]
    # Seuls les salariés du lot partent. Un salarié créé à la main a lui aussi une
    # adresse technique : l'adresse ne prouve rien, les éléments du lot si.
    etrangers = [s for s in nouveaux if str(s.get("id")) not in du_lot]
    if etrangers:
        logger.info(
            "Annulation du lot %s refusée : %d salarié(s) hors du dépôt (%s)",
            lot_id, len(etrangers), ", ".join(_initiales(s) for s in etrangers),
        )
        noms = ", ".join(_nom(s) for s in etrangers[:5]) + (" …" if len(etrangers) > 5 else "")
        return examen.refuser(
            f"{len(etrangers)} salarié(s) de la société ne viennent pas de ce dépôt ({noms}) : "
            "créés à la main ou par un autre dépôt, l'annulation les supprimerait. Retirez-les "
            "d'abord, ou gardez le dépôt. Rien n'a été retiré."
        )
    examen.salaries = [s for s in nouveaux if str(s.get("id")) in du_lot]
    # Une annulation interrompue a pu retirer les fiches avant leurs comptes : la
    # relance reprend ce que la première avait noté.
    deja_notes = [
        dict(s) for s in ((annulation.get("a_retirer") or {}).get("salaries") or []) if isinstance(s, Mapping)
    ]
    presents = {str(s.get("id")) for s in examen.salaries}
    examen.salaries += [s for s in deja_notes if str(s.get("id")) not in presents]

    refus_des_bulletins = _brouillons_du_depot(examen)
    if refus_des_bulletins:
        return examen.refuser(refus_des_bulletins)

    verrous = _garde_des_verrous(examen)
    if verrous:
        return examen.refuser(verrous)

    comptes = sorted({str(s["user_id"]) for s in examen.salaries if s.get("user_id")})
    autres = sorted({str(a.get("user_id")) for a in acces if a.get("user_id")} - set(comptes))
    reels, gardes = 0, 0
    ailleurs: List[str] = []
    try:
        for user_id in comptes:
            email = repo.email_du_compte(user_id)
            if email is not None and not _est_un_compte_de_l_import(email):
                reels += 1
            elif repo.a_un_acces_ailleurs(user_id, company_id):
                ailleurs.append(user_id)
        for user_id in autres:
            email = repo.email_du_compte(user_id)
            if email is not None and not _est_un_compte_de_l_import(email):
                gardes += 1
    except Exception:  # noqa: BLE001
        logger.exception("Comptes de %s illisibles", company_id)
        return examen.refuser(
            "Martine n'a pas pu lire les comptes des salariés : rien n'a été retiré. "
            "Recommencez dans quelques minutes."
        )
    if reels:
        return examen.refuser(
            f"{reels} salarié(s) du dépôt ont un compte à leur vraie adresse (activé après le "
            "dépôt) : l'annulation supprimerait de vrais comptes. Rien n'a été retiré."
        )
    examen.comptes = comptes
    examen.comptes_ailleurs = ailleurs
    examen.acces_gardes = gardes

    if inventaire:
        try:
            _inventaire(examen)
        except PhotoIncomplete as illisibles:
            return examen.refuser(
                f"Martine n'a pas pu lire {len(illisibles.tables)} table(s) de la société : rien "
                "n'a été retiré. Recommencez dans quelques minutes."
            )
        except Exception:  # noqa: BLE001
            logger.exception("Inventaire de %s illisible", company_id)
            return examen.refuser(
                "Martine n'a pas pu lire ce que le dépôt a créé : rien n'a été retiré. "
                "Recommencez dans quelques minutes."
            )
    return examen


def _est_un_brouillon(bulletin: Mapping[str, Any]) -> bool:
    return str(bulletin.get("status") or "") == repo.BULLETIN_BROUILLON


def _garde_de_paie(company_id: str, brouillons_permis: Optional[Iterable[str]] = None) -> Optional[str]:
    """La paie qui refuse l'annulation. Les bulletins en brouillon ne refusent pas :
    tous à l'examen (`brouillons_permis` None), puis seulement ceux que l'aperçu a
    comptés (un brouillon calculé pendant l'annulation refuse ; relancer le compte)."""
    try:
        lignes = repo.lignes_de_paie(company_id)
        n = lignes.get("payslips") or 0
        bulletins = repo.bulletins_de_la_societe(company_id) if n else []
    except Exception:  # noqa: BLE001 - une garde illisible ferme
        logger.exception("Gardes de paie illisibles pour %s", company_id)
        return (
            "Martine n'a pas pu vérifier que la société n'a pas de paie : rien n'a été retiré. "
            "Recommencez dans quelques minutes."
        )
    permis = None if brouillons_permis is None else {str(b) for b in brouillons_permis}
    brouillons = [b for b in bulletins if _est_un_brouillon(b)]
    acceptes = [b for b in brouillons if permis is None or str(b.get("id")) in permis]
    # Un nombre plus grand que la liste lue (bulletin apparu entre les deux
    # lectures) compte comme validé : jamais un bulletin inconnu pris pour un brouillon.
    valides = max(n - len(brouillons), sum(1 for b in bulletins if not _est_un_brouillon(b)))
    if valides:
        return _rien_n_est_retire(MESSAGES_DE_PAIE["payslips"].format(n=valides))
    nouveaux = len(brouillons) - len(acceptes)
    if nouveaux:
        return (
            f"{nouveaux} bulletin(s) en brouillon calculé(s) pendant l'annulation : relancez, "
            "l'aperçu les comptera. Rien n'a été retiré."
        )
    for table in repo.TABLES_DE_PAIE:
        if table == "payslips":
            continue
        n = lignes.get(table) or 0
        if n:
            return _rien_n_est_retire(MESSAGES_DE_PAIE[table].format(n=n))
    return None


def _brouillons_du_depot(examen: Examen) -> Optional[str]:
    """Les bulletins en brouillon de la société, notés pour partir avec les salariés
    du dépôt ; un brouillon d'un autre salarié refuse. Une lecture ratée refuse."""
    try:
        bulletins = repo.bulletins_de_la_societe(str(examen.company_id))
    except Exception:  # noqa: BLE001
        logger.exception("Bulletins de %s illisibles", examen.company_id)
        return (
            "Martine n'a pas pu lire les bulletins de la société : rien n'a été retiré. "
            "Recommencez dans quelques minutes."
        )
    du_depot = {str(s["id"]) for s in examen.salaries if s.get("id")}
    valides = [b for b in bulletins if not _est_un_brouillon(b)]
    if valides:
        return _rien_n_est_retire(MESSAGES_DE_PAIE["payslips"].format(n=len(valides)))
    autres = [b for b in bulletins if str(b.get("employee_id")) not in du_depot]
    if autres:
        return (
            f"{len(autres)} bulletin(s) en brouillon de la société ne sont pas ceux des salariés "
            "de ce dépôt : l'annulation ne les retire pas. Rien n'a été retiré."
        )
    examen.brouillons = sorted(str(b["id"]) for b in bulletins if b.get("id"))
    return None


def _garde_des_verrous(examen: Examen) -> Optional[str]:
    """Un bulletin en cours de génération (verrou non expiré) pour un salarié du lot
    ou de la société : refus. Une lecture impossible refuse aussi."""
    ids = sorted({*examen.ids_de_la_societe, *(str(s["id"]) for s in examen.salaries if s.get("id"))})
    try:
        actifs = repo.verrous_de_generation_actifs(ids)
    except Exception:  # noqa: BLE001
        logger.exception("Verrous de génération illisibles pour %s", examen.company_id)
        return (
            "Martine n'a pas pu vérifier qu'aucun bulletin n'est en cours de génération : rien "
            "n'a été retiré. Recommencez dans quelques minutes."
        )
    if actifs:
        return _rien_n_est_retire(
            "Un bulletin est en cours de génération pour un salarié de la société (attendez "
            "une minute, puis recommencez)"
        )
    return None


def _garde(examen: Examen) -> Optional[str]:
    return _garde_de_paie(str(examen.company_id), examen.brouillons) or _garde_des_verrous(examen)


def _inventaire(examen: Examen) -> None:
    """Table par table, les lignes à retirer : celles que la photo n'a pas vues
    (None : toutes, table sans `id` vide avant le dépôt). Une table sans `id` déjà
    remplie avant reste telle quelle (dite). Une équipe qui porte les droits d'un
    compte gardé reste (sinon ses droits partiraient avec elle)."""
    cid = str(examen.company_id)
    photo = examen.photo or {}
    gardees = photo.get("lignes") or {}
    sans_id_avant = photo.get("sans_id") or {}
    a_lire = [
        t
        for t in (photo.get("tables_lues") or [])
        if t not in TABLES_JAMAIS_VIDEES and t != BASCULE and t in TABLES_DE_LA_SOCIETE
    ]
    for table, lu in _lire_les_tables(cid, a_lire).items():
        if table in TABLES_SANS_ID:
            if lu:
                if sans_id_avant.get(table):
                    examen.laissees.append(table)
                else:
                    examen.lignes[table] = None
                    examen.decompte[table] = int(lu)
            continue
        deja_la = set(gardees.get(table) or [])
        ids = [i for i in lu if i not in deja_la]
        if ids:
            examen.lignes[table] = ids
            examen.decompte[table] = len(ids)
    equipes = examen.lignes.get(EQUIPES) or []
    if equipes:
        examen.equipes_gardees = repo.equipes_avec_des_droits(cid, equipes, examen.comptes)
        reste = [e for e in equipes if e not in set(examen.equipes_gardees)]
        if reste:
            examen.lignes[EQUIPES] = reste
            examen.decompte[EQUIPES] = len(reste)
        else:
            examen.lignes.pop(EQUIPES, None)
            examen.decompte.pop(EQUIPES, None)




#: Journaux et historiques : dits à part (« N lignes de journal »), jamais « réglages ».
JOURNAUX = frozenset(
    {
        "hr_deadline_reminder_logs",
        "planning_lock_history",
        "exports_history",
        "export_dispatches",
        "copilot_interactions",
        "relectures_ia_vus",
        "relectures_ia_bulletins",
        "recruitment_timeline_events",
        "payroll_preflight_acknowledgements",
        "payroll_anomaly_resolutions",
        "schedule_import_runs",
    }
)


def _accorder(n: int, singulier: str, pluriel: str) -> str:
    return singulier.format(n=n) if n == 1 else pluriel.format(n=n)


def ce_qui_sera_retire(decompte: Mapping[str, int]) -> Dict[str, List[str]]:
    """Le décompte par table, en clair et sans nom de table : les données de la DSN
    au niveau de la société, et ce qui a été créé après le dépôt (repli « N autres
    réglages » pour une table sans libellé). Les lignes des salariés du dépôt sont
    dites par la phrase des salariés."""
    donnees_dsn: List[str] = []
    crees_apres: List[str] = []
    autres = journaux = 0
    for table, n in sorted(decompte.items(), key=lambda t: (-t[1], t[0])):
        if not n or table in TABLES_DES_SALARIES_DU_DEPOT or table.startswith("employee_"):
            continue  # dit par la phrase des salariés
        if table in JOURNAUX:
            journaux += n
        elif table in DONNEES_DE_LA_DSN:
            donnees_dsn.append(_accorder(n, *DONNEES_DE_LA_DSN[table]))
        elif table in LIBELLES_CREES_APRES:
            crees_apres.append(_accorder(n, *LIBELLES_CREES_APRES[table]))
        else:
            autres += n
    if autres:
        crees_apres.append(_accorder(autres, "1 autre réglage", "{n} autres réglages"))
    return {"donnees_dsn": donnees_dsn, "crees_apres": crees_apres, "journaux": journaux}


def _laissees_en_clair(tables: List[str]) -> List[str]:
    return [
        (DONNEES_DE_LA_DSN.get(t) or LIBELLES_CREES_APRES.get(t) or ("un réglage", ""))[0].replace("1 ", "un ")
        for t in tables
    ]


#: Les clés de `companies.settings` que le dépôt écrit (`commit.py`,
#: `societe_vierge.identite_de_la_dsn` : organismes et bordereaux de la DSN).
CLES_DE_REGLAGES_DU_DEPOT = ("dsn_import",)


def reglages_rendus(actuels: Any, photo: Mapping[str, Any]) -> Dict[str, Any]:
    """`companies.settings` après l'annulation : les réglages d'aujourd'hui, sauf les
    clés que le dépôt écrit, rendues telles qu'avant lui (retirées si absentes).
    Les réglages changés après le dépôt (paiement, banque, seuils, taux) restent."""
    reglages = dict(actuels) if isinstance(actuels, Mapping) else {}
    avant = (photo.get("identite") or {}).get("settings")
    avant = avant if isinstance(avant, Mapping) else {}
    for cle in CLES_DE_REGLAGES_DU_DEPOT:
        if cle in avant:
            reglages[cle] = avant[cle]
        else:
            reglages.pop(cle, None)
    return reglages


def reglages_changes_apres(actuels: Any, photo: Mapping[str, Any]) -> int:
    """Le nombre de réglages de la société changés depuis le dépôt (hors ceux du
    dépôt) : ils restent tels quels, l'aperçu le dit."""
    reglages = dict(actuels) if isinstance(actuels, Mapping) else {}
    avant = (photo.get("identite") or {}).get("settings")
    avant = avant if isinstance(avant, Mapping) else {}
    cles = (set(reglages) | set(avant)) - set(CLES_DE_REGLAGES_DU_DEPOT)
    return sum(1 for c in cles if reglages.get(c) != avant.get(c))


def identite_rendue(examen: "Examen", societe_actuelle: Mapping[str, Any]) -> Dict[str, Any]:
    """Les colonnes de `companies` remises : celles que le dépôt écrit, d'après la
    photo ; dans `settings`, seulement les clés du dépôt."""
    identite = {k: v for k, v in ((examen.photo or {}).get("identite") or {}).items() if k != "settings"}
    identite["settings"] = reglages_rendus(societe_actuelle.get("settings"), examen.photo or {})
    return identite


def apercu(batch_id: str, perimetre: Optional[PerimetreImport] = None) -> Dict[str, Any]:
    """Ce que l'écran annonce avant de confirmer. Lecture seule."""
    batch = _lot(batch_id, perimetre)
    examen = examiner(batch, perimetre)
    en_clair = ce_qui_sera_retire(examen.decompte)
    return {
        "batch_id": str(batch_id),
        "possible": examen.refus is None,
        "refus": examen.refus,
        "company_id": examen.company_id,
        "nom_actuel": examen.societe.get("company_name"),
        "nom_avant": examen.nom_avant,
        "salaries": len(examen.salaries),
        "brouillons": len(examen.brouillons),
        "reinitialisable": examen.reinitialisable,
        "comptes": len(examen.comptes) - len(examen.comptes_ailleurs),
        "comptes_gardes_ailleurs": len(examen.comptes_ailleurs),
        "acces_gardes": examen.acces_gardes,
        "bascule": _bascule_du_lot(batch),
        "periode_min": batch.get("period_min"),
        "periode_max": batch.get("period_max"),
        "avec_photo": examen.photo is not None,
        "lignes_a_retirer": dict(sorted(examen.decompte.items(), key=lambda t: (-t[1], t[0]))),
        "donnees_dsn": en_clair["donnees_dsn"],
        "crees_apres": en_clair["crees_apres"],
        "journaux": en_clair["journaux"],
        "reglages_gardes": (
            reglages_changes_apres(examen.societe.get("settings"), examen.photo) if examen.photo else 0
        ),
        "equipes_gardees": len(examen.equipes_gardees),
        "laissees": _laissees_en_clair(examen.laissees),
        "annulation_en_suspens": phrase_en_suspens(batch),
    }


def _bascule_du_lot(batch: Mapping[str, Any]) -> Optional[str]:
    for rapport in ((batch.get("summary") or {}).get("commit_report") or {}).get("reprise_des_cumuls") or []:
        if isinstance(rapport, Mapping) and rapport.get("etat") == "posee" and rapport.get("mois_de_bascule"):
            return str(rapport["mois_de_bascule"])
    return None


def societe_du_lot(batch_id: str, perimetre: Optional[PerimetreImport] = None) -> Optional[str]:
    """La société que l'annulation viserait (contrôle des droits avant d'écrire)."""
    batch = _lot(batch_id, perimetre)
    return societe_du_depot(batch)


# --- L'annulation -----------------------------------------------------------------


def _normaliser(nom: Any) -> str:
    texte = unicodedata.normalize("NFKC", str(nom or "")).replace("’", "'")
    return " ".join(texte.split()).casefold()


def confirmation_valide(tapee: Any, nom: Any) -> bool:
    return bool(_normaliser(nom)) and _normaliser(tapee) == _normaliser(nom)


def _retirer_la_bascule(examen: Examen) -> int:
    cid = str(examen.company_id)
    gardees = set(((examen.photo or {}).get("lignes") or {}).get(BASCULE) or [])
    ids = [i for i in repo.ids_des_lignes(BASCULE, cid) if i not in gardees]
    return repo.retirer_les_lignes(BASCULE, cid, ids) if ids else 0


def _lire_les_fichiers(examen: Examen) -> Dict[str, Any]:
    """Avant toute écriture : les fichiers à retirer (PDF d'identifiants de chaque
    salarié retiré, documents des lignes retirées) et les dossiers de cumuls du
    disque à vider. Une fiche retirée emporte les lignes qui nomment ses documents."""
    cid = str(examen.company_id)
    fichiers: Dict[str, set[str]] = {}
    for s in examen.salaries:
        for cle in {s.get("id"), s.get("user_id"), s.get("employee_folder_name")}:
            if not cle:
                continue
            for bucket in BUCKETS_DU_SALARIE:
                fichiers.setdefault(bucket, set()).update(repo.fichiers_du_dossier(bucket, f"{cid}/{cle}"))
        if s.get("id"):  # documents de sortie publiés dans l'espace du salarié
            fichiers.setdefault("exit_documents", set()).update(
                repo.fichiers_du_dossier("exit_documents", f"employees/{s['id']}")
            )
    for table, colonnes, bucket in DOCUMENTS_PAR_LIGNE:
        ids = examen.lignes.get(table)
        if not ids:
            continue
        for colonne in colonnes:
            fichiers.setdefault(bucket, set()).update(repo.chemins_des_documents(table, colonne, cid, ids))
    # Cumuls sur le disque (`data/employes/NOM_Prenom/cumuls/MM.json`) : un redépôt
    # enchaîne sur le mois d'avant qu'il y trouve. Un dossier qu'un homonyme d'une
    # autre société partage reste (ses cumuls y sont aussi).
    retires_ids = {str(s.get("id")) for s in examen.salaries}
    dossiers, partages = [], 0
    for dossier in sorted({str(s["employee_folder_name"]) for s in examen.salaries if s.get("employee_folder_name")}):
        if set(repo.salaries_du_dossier(dossier)) - retires_ids:
            partages += 1
        else:
            dossiers.append(dossier)
    return {
        "fichiers": {b: sorted(c) for b, c in fichiers.items() if c},
        "dossiers": dossiers,
        "dossiers_partages": partages,
    }


def _retirer_les_fichiers(plan: Mapping[str, Any]) -> Dict[str, int]:
    retires = {"fichiers": 0, "cumuls": 0, "dossiers_partages": int(plan.get("dossiers_partages") or 0)}
    for bucket, chemins in (plan.get("fichiers") or {}).items():
        retires["fichiers"] += repo.retirer_les_fichiers(bucket, list(chemins))
    for dossier in plan.get("dossiers") or []:
        retires["cumuls"] += sum(1 for mois in range(1, 13) if delete_cumuls_file(dossier, mois))
    return retires


class PaieApparue(AnnulationRefusee):
    """La garde refaite juste avant de retirer les fiches a trouvé une paie, ou un
    bulletin en cours de génération."""


DEJA_LES_SALARIES = "les salariés du dépôt et leurs données"
DEJA_DES_DONNEES = "des données de la société créées par le dépôt ou après lui"
DEJA_LES_BROUILLONS = "les bulletins en brouillon des salariés du dépôt"


def retirer_par_essais(
    company_id: str,
    a_retirer: Mapping[str, Optional[List[str]]],
    *,
    garde_des_fiches: Callable[[], Optional[str]],
    retire_ici: List[str],
    salaries: List[str],
    note_fiches: str,
    note_autres: str,
) -> Dict[str, int]:
    """Les fiches d'abord, la garde refaite juste avant chaque essai (un bulletin
    part avec sa fiche : clé en cascade) ; puis le reste, clés étrangères par essais
    successifs. `retire_ici` note ce qui est parti, pour le dire si ça s'arrête.
    Sert aussi à « Réinitialiser une société de test »."""
    restantes = sorted(a_retirer, key=lambda t: t != FICHES)
    retirees: Dict[str, int] = {}
    for _ in range(ESSAIS):
        erreurs: Dict[str, str] = {}
        for table in restantes:
            if table == FICHES:
                refus = garde_des_fiches()
                if refus:
                    raise PaieApparue(refus)
            try:
                n = repo.retirer_les_lignes(table, company_id, a_retirer[table])
            except Exception as exc:  # noqa: BLE001 - clé étrangère : au tour suivant
                erreurs[table] = str(exc)[:200]
                continue
            ids = a_retirer[table]
            retirees[table] = len(ids) if ids is not None else n
            note = note_fiches if table == FICHES else note_autres
            if note not in retire_ici:
                retire_ici.append(note)
        restantes = list(erreurs)
        if not restantes:
            break
    if restantes:
        raise RuntimeError("lignes non retirées dans " + ", ".join(sorted(restantes)))
    for table in TABLES_PAR_SALARIE:  # filet : la fiche les emporte déjà (clé en cascade)
        try:
            repo.retirer_par_salarie(table, salaries)
        except Exception:  # noqa: BLE001
            logger.warning("Retrait : %s non retirée par salarié", table)
    return retirees


def _retirer_les_lignes(examen: Examen, retire_ici: List[str]) -> Dict[str, int]:
    """Les brouillons des salariés du dépôt (garde et verrous refaits juste avant ;
    un brouillon validé entre-temps reste, et la garde des fiches refuse), puis
    les fiches et le reste des lignes."""
    cid = str(examen.company_id)
    brouillons = 0
    if examen.brouillons:
        refus = _garde(examen)
        if refus:
            raise PaieApparue(refus)
        brouillons = repo.retirer_les_brouillons(cid, examen.brouillons)
        if brouillons:
            retire_ici.append(DEJA_LES_BROUILLONS)
    retirees = retirer_par_essais(
        cid,
        examen.lignes,
        garde_des_fiches=lambda: _garde(examen),
        retire_ici=retire_ici,
        salaries=[str(s["id"]) for s in examen.salaries if s.get("id")],
        note_fiches=DEJA_LES_SALARIES,
        note_autres=DEJA_DES_DONNEES,
    )
    if brouillons:
        retirees["payslips"] = brouillons
    return retirees


ETAPES = {
    "gardes": "vérification",
    "lignes": "salariés et données de la société",
    "bascule": "reprise de la paie",
    "fichiers": "fichiers",
    "comptes": "comptes des salariés",
    "identite": "identité de la société",
    "lot": "historique",
}


def _fusionner(plan: Dict[str, Any], notes: Mapping[str, Any]) -> Dict[str, Any]:
    """Le plan des fichiers de ce clic, plus ceux qu'une annulation arrêtée avait lus :
    une fiche déjà retirée n'est plus là pour dire où étaient ses documents."""
    fichiers = {b: set(c) for b, c in (plan.get("fichiers") or {}).items()}
    for bucket, chemins in (notes.get("fichiers") or {}).items():
        fichiers.setdefault(bucket, set()).update(chemins or [])
    return {
        "fichiers": {b: sorted(c) for b, c in fichiers.items() if c},
        # Les dossiers de cumuls ne sont pas repris des notes : le plan les recalcule
        # avec le contrôle des homonymes (un homonyme d'une autre société apparu
        # entre l'arrêt et la relance garde ses cumuls). Un dossier oublié est vidé
        # au début du prochain dépôt dans la société vierge.
        "dossiers": sorted(plan.get("dossiers") or []),
        "dossiers_partages": int(plan.get("dossiers_partages") or 0),
    }


IDENTITE = "l'identité de la société"


def annuler(
    batch_id: str,
    *,
    confirmation: str,
    perimetre: Optional[PerimetreImport] = None,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Annule le dépôt et remet la société telle qu'avant. Lève `LookupError`,
    `AnnulationRefusee` ou `AnnulationInterrompue`."""
    batch = _lot(batch_id, perimetre)
    examen = examiner(batch, perimetre)
    if examen.refus:
        raise AnnulationRefusee(examen.refus)
    nom_actuel = str(examen.societe.get("company_name") or "")
    if not confirmation_valide(confirmation, nom_actuel):
        raise AnnulationRefusee(
            suite_d_une_annulation_arretee(
                f"Le nom tapé ne correspond pas à « {nom_actuel} » : rien n'a été retiré.",
                examen.deja_retire,
            )
        )
    cid = str(examen.company_id)
    precedente = annulation_du_lot(batch) or None
    notes_avant = (precedente or {}).get("a_retirer") or {}
    try:
        plan = _fusionner(_lire_les_fichiers(examen), notes_avant)
    except Exception:  # noqa: BLE001
        logger.exception("Fichiers du lot %s illisibles", batch_id)
        raise AnnulationRefusee(
            suite_d_une_annulation_arretee(
                "Martine n'a pas pu lire les fichiers du dépôt : rien n'a été retiré. Recommencez "
                "dans quelques minutes.",
                examen.deja_retire,
            )
        ) from None
    deja_avant = list(examen.deja_retire)
    retire_ici: List[str] = []
    debut = _maintenant().isoformat()
    jeton = uuid.uuid4().hex
    # Ce qui sera retiré, noté avant toute écriture : la relance d'une annulation
    # arrêtée le retrouve (fiches, comptes, fichiers, dossiers de cumuls).
    notes = {
        "salaries": [
            {k: s.get(k) for k in ("id", "user_id", "employee_folder_name")} for s in examen.salaries
        ],
        "fichiers": plan["fichiers"],
        "dossiers": plan["dossiers"],
    }

    def deja() -> List[str]:
        return [*deja_avant, *(r for r in retire_ici if r not in deja_avant)]

    def marque_en_cours(etape: str) -> Dict[str, Any]:
        return {"etat": EN_COURS, "debut": debut, "depuis": _maintenant().isoformat(), "etape": etape,
                "par": user_id, "jeton": jeton, "a_retirer": notes, "deja_retire": deja(),
                "identite_rendue": IDENTITE in deja()}

    _commencer(batch, marque_en_cours("gardes"))

    def avancer(etape: str) -> None:
        """Avant chaque étape qui écrit : elle est notée, avec ce qui est déjà retiré
        (un serveur coupé en route laisse une marque qui le dit)."""
        _marquer(batch_id, marque_en_cours(etape))

    def arret(etape: str, message: str, detail: Optional[str] = None) -> None:
        try:
            _marquer(
                batch_id,
                {"etat": INTERROMPUE, "etape": etape, "message": message, "detail": detail,
                 "le": _maintenant().isoformat(), "a_retirer": notes, "deja_retire": deja(),
                 "identite_rendue": IDENTITE in deja()},
            )
        except Exception:  # noqa: BLE001 - la marque « en cours » finira « interrompue » seule
            logger.exception("Lot %s : l'arrêt n'a pas pu être noté", batch_id)

    etape = "gardes"
    bilan: Dict[str, Any] = {}
    try:
        refus = _garde(examen)
        if refus:
            raise AnnulationRefusee(refus)
        etape = "lignes"
        avancer(etape)
        bilan["lignes"] = _retirer_les_lignes(examen, retire_ici)
        etape = "bascule"
        avancer(etape)
        bilan["bascule"] = _retirer_la_bascule(examen)
        if bilan["bascule"]:
            retire_ici.append("la reprise de la paie")
        etape = "fichiers"
        avancer(etape)
        bilan.update(_retirer_les_fichiers(plan))
        retire_ici.append("les fichiers du dépôt")
        etape = "comptes"
        avancer(etape)
        statuts = [repo.retirer_le_compte_importe(uid, cid) for uid in examen.comptes]
        retire_ici.append("les comptes salariés du dépôt")
        etape = "identite"
        avancer(etape)
        identite = identite_rendue(examen, repo.find_company_by_id(cid) or examen.societe)
        repo.restaurer_l_identite(cid, identite)
        retire_ici.append(IDENTITE)
        etape = "lot"
        le = _maintenant().isoformat()
        resultat = {
            "batch_id": str(batch_id),
            "company_id": cid,
            "nom_avant_annulation": nom_actuel,
            "nom_apres_annulation": identite.get("company_name") or examen.nom_avant,
            "salaries_retires": len(examen.salaries),
            "brouillons_retires": int(bilan["lignes"].get("payslips") or 0),
            "comptes_retires": statuts.count(repo.COMPTE_SUPPRIME),
            "comptes_gardes_ailleurs": statuts.count(repo.COMPTE_GARDE_ACCES_AILLEURS),
            "comptes_gardes_adresse_reelle": statuts.count(repo.COMPTE_GARDE_ADRESSE_REELLE),
            "acces_gardes": examen.acces_gardes,
            "fichiers_retires": bilan.get("fichiers", 0),
            "cumuls_effaces": bilan.get("cumuls", 0),
            "dossiers_partages": bilan.get("dossiers_partages", 0),
            "lignes_retirees": bilan["lignes"],
            "bascule_retiree": bool(bilan["bascule"]),
            "tables_laissees": _laissees_en_clair(examen.laissees),
            "equipes_gardees": len(examen.equipes_gardees),
            "reglages_gardes": reglages_changes_apres(examen.societe.get("settings"), examen.photo or {}),
        }
        resultat["vierge"] = repo.societe_est_vierge(cid)
        resultat["message"] = phrase_du_resultat(resultat)
        _marquer(
            batch_id,
            {"etat": FAITE, "debut": debut, "le": le, "par": user_id, "bilan": resultat},
            status="failed",
            error_message=f"Dépôt annulé le {_date_en_clair(le)}.",
        )
        return resultat
    except AnnulationRefusee as refus_tardif:
        if not retire_ici:
            # Rien n'a été retiré par ce clic : le lot redevient tel qu'avant lui.
            try:
                _marquer(batch_id, precedente)
            except Exception:  # noqa: BLE001
                logger.exception("Lot %s : la marque n'a pas pu être rendue", batch_id)
            raise AnnulationRefusee(suite_d_une_annulation_arretee(refus_tardif.message, deja_avant)) from None
        cause = re.sub(r"\s*Rien n'a été retiré\.", "", refus_tardif.message).strip()
        message = (
            f"{cause} L'annulation s'est arrêtée en route : elle a déjà retiré "
            f"{liste_en_clair(deja())}"
            + (", la société garde son nom de la DSN" if IDENTITE not in deja() else "")
            + ". Relancez « Annuler ce dépôt » pour finir le travail une fois ce point réglé."
        )
        arret(etape, message)
        raise AnnulationRefusee(message) from refus_tardif
    except Exception as exc:  # noqa: BLE001
        logger.exception("Annulation du lot %s interrompue à l'étape %s", batch_id, etape)
        if not retire_ici and not deja_avant:
            try:
                _marquer(batch_id, precedente)
            except Exception:  # noqa: BLE001
                logger.exception("Lot %s : la marque n'a pas pu être retirée", batch_id)
            raise AnnulationInterrompue(
                f"L'annulation n'a pas pu commencer (étape « {ETAPES[etape]} ») : rien n'a été "
                "retiré. Recommencez dans quelques minutes."
            ) from exc
        message = (
            f"L'annulation s'est arrêtée à l'étape « {ETAPES[etape]} ». Elle a déjà retiré "
            f"{liste_en_clair(deja())}"
            + (", la société garde son nom de la DSN" if IDENTITE not in deja() else "")
            + ". Relancez « Annuler ce dépôt » pour finir le travail."
        )
        arret(etape, message, str(exc)[:500])
        raise AnnulationInterrompue(message) from exc


def phrase_du_resultat(r: Mapping[str, Any]) -> str:
    """Ce que l'écran dit une fois l'annulation faite (jamais d'état silencieux)."""
    morceaux = [
        f"Dépôt annulé : {r.get('salaries_retires', 0)} salarié(s) et "
        f"{r.get('comptes_retires', 0)} compte(s) du dépôt retirés, avec leurs absences, "
        "sorties et cumuls"
        + (
            f", {r['brouillons_retires']} bulletin(s) en brouillon"
            if r.get("brouillons_retires")
            else ""
        )
        + (", et la reprise de la paie" if r.get("bascule_retiree") else "")
        + "."
    ]
    morceaux.append(
        f"« {r.get('nom_avant_annulation')} » est redevenue « {r.get('nom_apres_annulation')} »."
    )
    if r.get("acces_gardes"):
        morceaux.append(f"Les accès des autres comptes ({r['acces_gardes']}) sont gardés.")
    if r.get("equipes_gardees"):
        morceaux.append(
            f"{r['equipes_gardees']} équipe(s) gardée(s) : elles portent les droits d'autres comptes."
        )
    if r.get("comptes_gardes_ailleurs"):
        morceaux.append(
            f"{r['comptes_gardes_ailleurs']} compte(s) du dépôt gardé(s) : ils ont un accès à une autre société."
        )
    if r.get("comptes_gardes_adresse_reelle"):
        morceaux.append(
            f"{r['comptes_gardes_adresse_reelle']} compte(s) du dépôt gardé(s) : activé(s) à une vraie "
            "adresse pendant l'annulation."
        )
    if r.get("dossiers_partages"):
        morceaux.append(
            f"{r['dossiers_partages']} dossier(s) de cumuls sur le disque laissé(s) : un homonyme d'une "
            "autre société les partage."
        )
    if r.get("reglages_gardes"):
        morceaux.append(
            f"{r['reglages_gardes']} réglage(s) de la société changé(s) après le dépôt reste(nt) tel(s) quel(s)."
        )
    if r.get("tables_laissees"):
        morceaux.append(
            "Gardé tel qu'avant le dépôt : " + liste_en_clair(list(r["tables_laissees"])) + "."
        )
    if r.get("vierge"):
        morceaux.append("Un nouveau dépôt peut être fait tout de suite.")
    else:
        morceaux.append("Attention : Martine ne voit pas encore la société comme vide.")
    return " ".join(morceaux)
