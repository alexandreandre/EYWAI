"""Annuler un dépôt de DSN (lot V2, décision d'Alexandre du 02/12/2026).

La RH du client et les experts-comptables essaient l'import DSN dans une société vide : le
dépôt la remplit (identité, salariés et comptes, soldes d'ouverture, bascule,
totaux DSN, absences, sorties). « Annuler ce dépôt » la remet telle qu'avant,
pour recommencer autant de fois qu'il le faut, seul, depuis l'écran.

Ce qui s'annule : un lot validé qui a rempli une société vierge
(`societe_vierge.py`). À la validation, Martine a pris une photo de la société
(`CLE_PHOTO` dans le résumé du lot) : ses colonnes d'identité et, table par
table, les lignes qu'elle avait déjà. L'annulation retire tout le reste. Un lot
validé avant la photo : la société redevient vierge seulement si elle ne
contient que ce que ce lot a créé, sinon refus. Un lot qui n'a pas rempli une
société vierge (société créée ou mise à jour par l'équipe Martine) : refus.

Jamais une vraie paie : refus si la société a un bulletin (même en brouillon),
une DSN préparée ou envoyée, une saisie du mois, une avance ou un acompte, une
saisie sur salaire ou un prêt. Seuls les comptes créés par l'import (adresse
technique @dsn-import.eywai.fr) sont supprimés ; les accès des autres comptes
(RH, expert-comptable) restent.

Ordre (celui de la remise à vide faite à la main le 02/12) : bascule ; fichiers
(stockage, cumuls écrits sur le disque du conteneur) ; lignes de la société (les
clés étrangères se règlent par essais successifs) ; accès, profils et comptes de
l'import ; identité de la société. Le lot est marqué « annulation en cours » au
départ et « annulé » en tout dernier : une annulation interrompue se relance, et
un lot annulé ne se valide plus (`refuser_un_lot_annule`).
"""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from app.core.logging import get_logger
from app.modules.dsn_import.application.cumuls import delete_cumuls_file
from app.modules.dsn_import.application.perimetre import PerimetreImport, lot_visible
from app.modules.dsn_import.application.societe_vierge import (
    CHAMPS_D_IDENTITE,
    CLE as CLE_SOCIETE_REMPLIE,
)
from app.modules.dsn_import.infrastructure import repository as repo
from app.modules.dsn_import.infrastructure.tables_de_la_societe import (
    TABLES_DE_LA_SOCIETE,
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

#: Tables sans `company_id` qui suivent un salarié retiré (filet ; la base les
#: retire déjà avec la fiche).
TABLES_PAR_SALARIE = ("employee_mutuelle_types", "participation_campaign_advances")

#: Le dépôt ne range ses fichiers que là : le PDF d'identifiants de chaque compte.
BUCKET_IDENTIFIANTS = "creation_compte"
#: Documents rangés par ligne (sortie, document généré) : (table, colonne, bucket).
DOCUMENTS_PAR_LIGNE = (
    ("exit_documents", "storage_path", "exit_documents"),
    ("generated_documents", "file_url", "generated_documents"),
)

#: Une annulation « en cours » plus vieille que ça s'est arrêtée sans le dire.
DUREE_MAX_EN_COURS = timedelta(minutes=15)
#: Essais successifs du retrait des lignes (ordre des clés étrangères).
ESSAIS = 10
#: Lectures de tables menées en même temps (photo, inventaire).
LECTURES_SIMULTANEES = 8

_PARIS = ZoneInfo("Europe/Paris")

MESSAGES_DE_PAIE = {
    "payslips": "La société a déjà {n} bulletin(s) de paie dans Martine (même en brouillon)",
    "dsn_transmissions": "Une DSN a été préparée ou envoyée depuis Martine pour cette société",
    "monthly_inputs": "Des saisies du mois ({n}) ont été faites pour cette société",
    "salary_advances": "Des avances ou acomptes ({n}) sont enregistrés pour cette société",
    "salary_seizures": "Des saisies sur salaire ({n}) sont enregistrées pour cette société",
    "employee_loans": "Des prêts aux salariés ({n}) sont enregistrés pour cette société",
}


class AnnulationRefusee(Exception):
    """Refus avant toute écriture, avec la phrase à montrer."""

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


# --- Le lot ---------------------------------------------------------------------


def _maintenant() -> datetime:
    return datetime.now(timezone.utc)


def _date_en_clair(iso: Any) -> str:
    try:
        return datetime.fromisoformat(str(iso)).astimezone(_PARIS).strftime("%d/%m/%Y à %Hh%M")
    except (TypeError, ValueError):
        return ""


def annulation_du_lot(batch: Mapping[str, Any] | None) -> Dict[str, Any]:
    annulation = ((batch or {}).get("summary") or {}).get(CLE_ANNULATION)
    return dict(annulation) if isinstance(annulation, Mapping) else {}


def lot_annule(batch: Mapping[str, Any] | None) -> bool:
    return annulation_du_lot(batch).get("etat") == FAITE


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
    return {str(i) for i in ids if i}


def _lot(batch_id: str, perimetre: Optional[PerimetreImport]) -> Dict[str, Any]:
    """Le lot, s'il est visible de ce périmètre ; sinon `LookupError` (même réponse
    qu'un lot inexistant)."""
    restreint = perimetre if perimetre is not None and not perimetre.super_admin else None
    batch = repo.get_batch(batch_id)
    if not batch or not lot_visible(batch, restreint):
        raise LookupError("Dépôt introuvable")
    return batch


def _marquer(batch_id: str, annulation: Dict[str, Any], **champs: Any) -> None:
    lot = repo.get_batch(batch_id) or {}
    summary = dict(lot.get("summary") or {})
    summary[CLE_ANNULATION] = annulation
    repo.update_batch(batch_id, {"summary": summary, **champs})


# --- La photo, prise à la validation --------------------------------------------


def tables_photographiees() -> List[str]:
    return [t for t in TABLES_DE_LA_SOCIETE if t not in TABLES_JAMAIS_VIDEES]


def _lire_les_tables(company_id: str, tables: List[str]) -> Dict[str, Any]:
    """Table par table, les identifiants des lignes de la société (le nombre pour
    une table sans `id`), ou l'exception si elle est illisible. Huit lectures à la
    fois : 150 lectures l'une après l'autre prenaient 27 s depuis un poste."""

    def lire(table: str) -> Any:
        try:
            if table in TABLES_SANS_ID:
                return repo.nombre_de_lignes(table, company_id)
            return repo.ids_des_lignes(table, company_id)
        except Exception as exc:  # noqa: BLE001 - rendue, pas levée
            return exc

    with ThreadPoolExecutor(max_workers=LECTURES_SIMULTANEES) as lecteurs:
        return dict(zip(tables, lecteurs.map(lire, tables)))


def prendre_la_photo(company_id: str, societe: Mapping[str, Any], *, vierge: bool) -> Dict[str, Any]:
    """L'état de la société avant le dépôt : son identité, et table par table les
    lignes qu'elle avait déjà (identifiants ; nombre pour une table sans `id`).
    Une table illisible n'est pas photographiée : l'annulation n'y touchera pas."""
    lignes: Dict[str, List[str]] = {}
    sans_id: Dict[str, int] = {}
    lues: List[str] = []
    for table, lu in _lire_les_tables(company_id, tables_photographiees()).items():
        if isinstance(lu, Exception):  # une table de moins, jamais un import refusé
            logger.warning("Photo avant dépôt : table %s illisible (%s)", table, lu)
            continue
        if table in TABLES_SANS_ID:
            if lu:
                sans_id[table] = int(lu)
        elif lu:
            lignes[table] = list(lu)
        lues.append(table)
    return {
        "version": 1,
        "company_id": str(company_id),
        "prise_le": _maintenant().isoformat(),
        "vierge": bool(vierge),
        "identite": {c: societe.get(c) for c in COLONNES_PHOTO if c in societe},
        "lignes": lignes,
        "sans_id": sans_id,
        "tables_lues": lues,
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
    comptes: List[str] = field(default_factory=list)
    acces_gardes: int = 0
    nom_avant: Optional[str] = None

    def refuser(self, message: str) -> "Examen":
        self.refus = message
        return self


def _rien_n_est_retire(phrase: str) -> str:
    return f"{phrase} : on ne défait jamais une paie. Rien n'a été retiré."


def _nom_avant(batch: Mapping[str, Any], photo: Optional[Mapping[str, Any]]) -> Optional[str]:
    summary = batch.get("summary") or {}
    candidats = (
        ((photo or {}).get("identite") or {}).get("company_name"),
        (summary.get(CLE_SOCIETE_REMPLIE) or {}).get("company_name"),
        ((summary.get("commit_report") or {}).get("societe_remplie") or {}).get("avant"),
    )
    return next((str(c) for c in candidats if c), None)


def _salaries_du_lot(batch_id: str) -> set[str]:
    """Les fiches que le lot a créées ou reconnues (éléments « salarié » validés)."""
    return {
        str(i.get("target_id"))
        for i in repo.list_items(batch_id)
        if i.get("item_type") == "employee" and i.get("target_id") and i.get("status") == "committed"
    }


def examiner(batch: Dict[str, Any], perimetre: Optional[PerimetreImport] = None) -> Examen:
    """Ce que l'annulation de ce lot retirerait, ou pourquoi elle est refusée.
    Lecture seule."""
    examen = Examen(batch=batch)
    annulation = annulation_du_lot(batch)
    etat = annulation.get("etat")
    if etat == FAITE:
        quand = _date_en_clair(annulation.get("le"))
        return examen.refuser(f"Ce dépôt est déjà annulé{f' (le {quand})' if quand else ''}.")
    if etat == EN_COURS:
        try:
            debut = datetime.fromisoformat(str(annulation.get("debut")))
        except (TypeError, ValueError):
            debut = None
        if debut is not None and debut.tzinfo is None:
            debut = debut.replace(tzinfo=timezone.utc)
        if debut is not None and _maintenant() - debut < DUREE_MAX_EN_COURS:
            return examen.refuser(
                "L'annulation de ce dépôt est déjà en cours : patientez une minute, puis "
                "rouvrez l'historique."
            )

    photo = photo_du_lot(batch)
    examen.photo = photo
    statut = batch.get("status")
    if statut != "committed" and not (statut == "failed" and photo):
        return examen.refuser(
            "Seul un dépôt importé s'annule : ce lot n'a rien écrit dans Martine (aperçu, "
            "import en cours ou échoué avant d'écrire)."
        )
    company_id = societe_du_depot(batch)
    if not company_id:
        return examen.refuser(
            "Ce dépôt n'a pas rempli une société vide : Martine ne sait l'annuler que dans ce "
            "cas. Une société créée ou mise à jour par un dépôt ne se défait pas d'ici. Rien "
            "n'a été retiré."
        )
    restreint = perimetre if perimetre is not None and not perimetre.super_admin else None
    if restreint is not None and not restreint.couvre(company_id):
        raise LookupError("Dépôt introuvable")
    examen.company_id = company_id
    societe = repo.find_company_by_id(company_id)
    if not societe:
        return examen.refuser("La société de ce dépôt n'existe plus dans Martine. Rien n'a été retiré.")
    examen.societe = dict(societe)

    if photo is not None and photo.get("vierge") is False:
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
    autres = [
        l
        for l in valides
        if str(l.get("id")) != lot_id and not lot_annule(l) and company_id in societes_ecrites(l)
    ]
    if autres:
        quand = _date_en_clair(autres[0].get("created_at"))
        return examen.refuser(
            f"Un autre dépôt validé{f' (le {quand})' if quand else ''} a aussi écrit dans cette "
            "société : Martine ne sait pas séparer ce que chacun a créé. Rien n'a été retiré."
        )

    examen.nom_avant = _nom_avant(batch, photo)
    if not examen.nom_avant:
        return examen.refuser(
            "Martine ne connaît pas le nom de la société avant ce dépôt : rien n'a été retiré."
        )

    try:
        salaries = repo.salaries_de_la_societe(company_id)
        acces = repo.acces_de_la_societe(company_id)
    except Exception:  # noqa: BLE001
        logger.exception("Salariés de %s illisibles", company_id)
        return examen.refuser(
            "Martine n'a pas pu lire les salariés de la société : rien n'a été retiré. "
            "Recommencez dans quelques minutes."
        )
    # Une annulation interrompue a pu retirer les fiches avant leurs comptes : la
    # relance reprend ce que la première avait noté.
    deja_notes = [
        dict(s) for s in ((annulation.get("a_retirer") or {}).get("salaries") or []) if isinstance(s, Mapping)
    ]
    if photo is not None:
        deja_la = set((photo.get("lignes") or {}).get("employees") or [])
        examen.salaries = [s for s in salaries if str(s.get("id")) not in deja_la]
    else:
        # Lot validé avant la photo : seulement si la société ne contient que lui.
        du_lot = _salaries_du_lot(lot_id)
        etrangers = [s for s in salaries if str(s.get("id")) not in du_lot]
        if etrangers:
            return examen.refuser(
                f"Ce dépôt a été validé avant que Martine garde l'état d'avant, et la société "
                f"contient {len(etrangers)} salarié(s) qu'il n'a pas créé(s) : Martine ne sait "
                "pas la remettre telle qu'avant. Rien n'a été retiré."
            )
        examen.salaries = salaries
    presents = {str(s.get("id")) for s in examen.salaries}
    examen.salaries += [s for s in deja_notes if str(s.get("id")) not in presents]

    comptes = sorted({str(s["user_id"]) for s in examen.salaries if s.get("user_id")})
    reels = 0
    for user_id in comptes:
        try:
            email = repo.email_du_compte(user_id)
        except Exception:  # noqa: BLE001
            logger.exception("Compte %s illisible", user_id)
            return examen.refuser(
                "Martine n'a pas pu lire les comptes des salariés : rien n'a été retiré. "
                "Recommencez dans quelques minutes."
            )
        if email is not None and not str(email).strip().lower().endswith(DOMAINE_IMPORT):
            reels += 1
    if reels:
        return examen.refuser(
            f"{reels} salarié(s) ont un compte à leur vraie adresse (activé après le dépôt) : "
            "l'annulation supprimerait de vrais comptes. Rien n'a été retiré."
        )
    examen.comptes = comptes
    examen.acces_gardes = len({str(a.get("user_id")) for a in acces} - set(comptes))
    return examen


def _garde_de_paie(company_id: str) -> Optional[str]:
    try:
        lignes = repo.lignes_de_paie(company_id)
    except Exception:  # noqa: BLE001 - une garde illisible ferme
        logger.exception("Gardes de paie illisibles pour %s", company_id)
        return (
            "Martine n'a pas pu vérifier que la société n'a pas de paie : rien n'a été retiré. "
            "Recommencez dans quelques minutes."
        )
    for table in repo.TABLES_DE_PAIE:
        n = lignes.get(table) or 0
        if n:
            return _rien_n_est_retire(MESSAGES_DE_PAIE[table].format(n=n))
    return None


def _bascule_du_lot(batch: Mapping[str, Any]) -> Optional[str]:
    for rapport in ((batch.get("summary") or {}).get("commit_report") or {}).get("reprise_des_cumuls") or []:
        if isinstance(rapport, Mapping) and rapport.get("etat") == "posee" and rapport.get("mois_de_bascule"):
            return str(rapport["mois_de_bascule"])
    return None


def apercu(batch_id: str, perimetre: Optional[PerimetreImport] = None) -> Dict[str, Any]:
    """Ce que l'écran annonce avant de confirmer. Lecture seule."""
    batch = _lot(batch_id, perimetre)
    examen = examiner(batch, perimetre)
    return {
        "batch_id": str(batch_id),
        "possible": examen.refus is None,
        "refus": examen.refus,
        "company_id": examen.company_id,
        "nom_actuel": examen.societe.get("company_name"),
        "nom_avant": examen.nom_avant,
        "salaries": len(examen.salaries),
        "comptes": len(examen.comptes),
        "acces_gardes": examen.acces_gardes,
        "bascule": _bascule_du_lot(batch),
        "periode_min": batch.get("period_min"),
        "periode_max": batch.get("period_max"),
        "avec_photo": examen.photo is not None,
    }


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


def _identite_vierge(societe: Mapping[str, Any], nom_avant: str) -> Dict[str, Any]:
    """Lot validé avant la photo : l'identité d'une société vierge, son nom d'avant."""
    identite: Dict[str, Any] = {c: None for c in CHAMPS_D_IDENTITE}
    identite.update(company_name=nom_avant, raison_sociale=nom_avant, effectif=0, idcc=None, dsn_sync_mode=None)
    settings = dict(societe.get("settings") or {}) if isinstance(societe.get("settings"), Mapping) else {}
    settings.pop("dsn_import", None)
    identite["settings"] = settings
    return identite


def _retirer_la_bascule(examen: Examen) -> int:
    cid = str(examen.company_id)
    gardees = set(((examen.photo or {}).get("lignes") or {}).get(BASCULE) or [])
    ids = [i for i in repo.ids_des_lignes(BASCULE, cid) if i not in gardees]
    return repo.retirer_les_lignes(BASCULE, cid, ids) if ids else 0


def _retirer_les_fichiers(examen: Examen, inventaire: Dict[str, Optional[List[str]]]) -> Dict[str, int]:
    """Le PDF d'identifiants de chaque salarié retiré, les documents des lignes
    retirées, et les cumuls que le dépôt a écrits sur le disque."""
    cid = str(examen.company_id)
    retires = {"fichiers": 0, "cumuls": 0, "dossiers_partages": 0}
    chemins: set[str] = set()
    for s in examen.salaries:
        for cle in {s.get("id"), s.get("user_id"), s.get("employee_folder_name")}:
            if cle:
                chemins.update(repo.fichiers_du_dossier(BUCKET_IDENTIFIANTS, f"{cid}/{cle}"))
    if chemins:
        retires["fichiers"] += repo.retirer_les_fichiers(BUCKET_IDENTIFIANTS, sorted(chemins))
    for table, colonne, bucket in DOCUMENTS_PAR_LIGNE:
        ids = inventaire.get(table)
        documents = repo.chemins_des_documents(table, colonne, cid, ids) if ids else []
        if documents:
            retires["fichiers"] += repo.retirer_les_fichiers(bucket, documents)

    # Cumuls sur le disque (`data/employes/NOM_Prenom/cumuls/MM.json`) : un redépôt
    # enchaîne sur le mois d'avant qu'il y trouve. Un dossier qu'un homonyme d'une
    # autre société partage reste (ses cumuls y sont aussi).
    retires_ids = {str(s.get("id")) for s in examen.salaries}
    for dossier in sorted({str(s["employee_folder_name"]) for s in examen.salaries if s.get("employee_folder_name")}):
        if set(repo.salaries_du_dossier(dossier)) - retires_ids:
            retires["dossiers_partages"] += 1
            continue
        retires["cumuls"] += sum(1 for mois in range(1, 13) if delete_cumuls_file(dossier, mois))
    return retires


def _inventaire(examen: Examen) -> tuple[Dict[str, Optional[List[str]]], List[str]]:
    """Table par table, les lignes à retirer : celles que la photo n'a pas vues
    (None : toutes, table sans `id` vide avant le dépôt). Rend aussi les tables
    laissées (illisibles, ou sans `id` déjà remplies avant)."""
    cid = str(examen.company_id)
    photo = examen.photo
    gardees = (photo or {}).get("lignes") or {}
    sans_id_avant = (photo or {}).get("sans_id") or {}
    tables = (photo or {}).get("tables_lues") if photo else tables_photographiees()
    a_retirer: Dict[str, Optional[List[str]]] = {}
    laissees: List[str] = []
    a_lire = [
        t
        for t in tables or []
        if t not in TABLES_JAMAIS_VIDEES and t != BASCULE and t in TABLES_DE_LA_SOCIETE
    ]
    for table, lu in _lire_les_tables(cid, a_lire).items():
        if isinstance(lu, Exception):
            logger.warning("Annulation : table %s illisible, laissée (%s)", table, lu)
            if photo is not None:
                laissees.append(table)
            continue
        if table in TABLES_SANS_ID:
            if lu:
                if sans_id_avant.get(table):
                    laissees.append(table)
                else:
                    a_retirer[table] = None
            continue
        deja_la = set(gardees.get(table) or [])
        ids = [i for i in lu if i not in deja_la]
        if ids:
            a_retirer[table] = ids
    return a_retirer, laissees


def _retirer_les_lignes(examen: Examen, a_retirer: Dict[str, Optional[List[str]]]) -> Dict[str, int]:
    cid = str(examen.company_id)
    salaries = [str(s["id"]) for s in examen.salaries if s.get("id")]
    for table in TABLES_PAR_SALARIE:
        try:
            repo.retirer_par_salarie(table, salaries)
        except Exception:  # noqa: BLE001 - la fiche les emporte (clé en cascade)
            logger.warning("Annulation : %s non retirée par salarié", table)
    # Les fiches en dernier : elles emportent la plupart de leurs lignes avec elles.
    restantes = sorted(a_retirer, key=lambda t: t == "employees")
    retirees: Dict[str, int] = {}
    erreurs: Dict[str, str] = {}
    for _ in range(ESSAIS):
        erreurs = {}
        for table in restantes:
            try:
                n = repo.retirer_les_lignes(table, cid, a_retirer[table])
                ids = a_retirer[table]
                retirees[table] = len(ids) if ids is not None else n
            except Exception as exc:  # noqa: BLE001 - clé étrangère : au tour suivant
                erreurs[table] = str(exc)[:200]
        restantes = list(erreurs)
        if not restantes:
            break
    if restantes:
        raise RuntimeError("lignes non retirées dans " + ", ".join(sorted(restantes)))
    return retirees


ETAPES = {
    "gardes": "vérification",
    "bascule": "reprise de la paie",
    "fichiers": "fichiers",
    "lignes": "données de la société",
    "comptes": "comptes des salariés",
    "identite": "identité de la société",
    "lot": "historique",
}


def annuler(
    batch_id: str,
    *,
    confirmation: str,
    perimetre: Optional[PerimetreImport] = None,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Annule le dépôt et remet la société telle qu'avant. Lève `LookupError`,
    `AnnulationRefusee` (rien n'est écrit) ou `AnnulationInterrompue`."""
    batch = _lot(batch_id, perimetre)
    examen = examiner(batch, perimetre)
    if examen.refus:
        raise AnnulationRefusee(examen.refus)
    nom_actuel = str(examen.societe.get("company_name") or "")
    if not confirmation_valide(confirmation, nom_actuel):
        raise AnnulationRefusee(
            f"Le nom tapé ne correspond pas à « {nom_actuel} » : rien n'a été retiré."
        )
    cid = str(examen.company_id)
    debut = _maintenant().isoformat()
    notes = {
        "salaries": [
            {k: s.get(k) for k in ("id", "user_id", "employee_folder_name")} for s in examen.salaries
        ]
    }
    _marquer(batch_id, {"etat": EN_COURS, "debut": debut, "par": user_id, "a_retirer": notes})

    etape = "gardes"
    bilan: Dict[str, Any] = {}
    try:
        # Dernière garde, juste avant d'écrire : une fiche retirée emporte ses
        # bulletins (clé en cascade).
        refus = _garde_de_paie(cid)
        if refus:
            raise AnnulationRefusee(refus)
        etape = "bascule"
        bilan["bascule"] = _retirer_la_bascule(examen)
        etape = "lignes"
        lignes, laissees = _inventaire(examen)
        etape = "fichiers"
        bilan.update(_retirer_les_fichiers(examen, lignes))
        etape = "lignes"
        bilan["lignes"] = _retirer_les_lignes(examen, lignes)
        bilan["laissees"] = laissees
        etape = "comptes"
        supprimes = sum(1 for uid in examen.comptes if repo.retirer_le_compte_importe(uid, cid))
        bilan["comptes"] = supprimes
        bilan["comptes_gardes_ailleurs"] = len(examen.comptes) - supprimes
        etape = "identite"
        identite = (
            dict(examen.photo.get("identite") or {})
            if examen.photo is not None
            else _identite_vierge(examen.societe, str(examen.nom_avant))
        )
        repo.restaurer_l_identite(cid, identite)
        etape = "lot"
        le = _maintenant().isoformat()
        resultat = {
            "batch_id": str(batch_id),
            "company_id": cid,
            "nom_avant_annulation": nom_actuel,
            "nom_apres_annulation": identite.get("company_name") or examen.nom_avant,
            "salaries_retires": len(examen.salaries),
            "comptes_retires": bilan["comptes"],
            "comptes_gardes_ailleurs": bilan["comptes_gardes_ailleurs"],
            "acces_gardes": examen.acces_gardes,
            "fichiers_retires": bilan.get("fichiers", 0),
            "cumuls_effaces": bilan.get("cumuls", 0),
            "dossiers_partages": bilan.get("dossiers_partages", 0),
            "lignes_retirees": bilan["lignes"],
            "bascule_retiree": bool(bilan["bascule"]),
            "tables_laissees": laissees,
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
        _marquer(
            batch_id,
            {"etat": INTERROMPUE, "etape": etape, "message": refus_tardif.message,
             "le": _maintenant().isoformat(), "a_retirer": notes},
        )
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("Annulation du lot %s interrompue à l'étape %s", batch_id, etape)
        message = (
            f"L'annulation s'est arrêtée à l'étape « {ETAPES[etape]} ». "
            + (
                "La société n'a pas encore repris son identité d'avant. "
                if etape != "lot"
                else ""
            )
            + "Relancez « Annuler ce dépôt » : ce qui est déjà retiré n'est pas recompté."
        )
        try:
            _marquer(
                batch_id,
                {"etat": INTERROMPUE, "etape": etape, "message": message, "detail": str(exc)[:500],
                 "le": _maintenant().isoformat(), "a_retirer": notes},
            )
        except Exception:  # noqa: BLE001
            logger.exception("Lot %s : l'interruption n'a pas pu être notée", batch_id)
        raise AnnulationInterrompue(message) from exc


def phrase_du_resultat(r: Mapping[str, Any]) -> str:
    """Ce que l'écran dit une fois l'annulation faite (jamais d'état silencieux)."""
    morceaux = [
        f"Dépôt annulé : {r.get('salaries_retires', 0)} salarié(s) et "
        f"{r.get('comptes_retires', 0)} compte(s) de l'import retirés, avec leurs absences, "
        "sorties et cumuls"
        + (", et la reprise de la paie" if r.get("bascule_retiree") else "")
        + "."
    ]
    morceaux.append(
        f"« {r.get('nom_avant_annulation')} » est redevenue « {r.get('nom_apres_annulation')} »."
    )
    if r.get("acces_gardes"):
        morceaux.append(f"Les accès des autres comptes ({r['acces_gardes']}) sont gardés.")
    if r.get("comptes_gardes_ailleurs"):
        morceaux.append(
            f"{r['comptes_gardes_ailleurs']} compte(s) de l'import gardé(s) : ils ont un accès à une autre société."
        )
    if r.get("dossiers_partages"):
        morceaux.append(
            f"{r['dossiers_partages']} dossier(s) de cumuls sur le disque laissé(s) : un homonyme d'une "
            "autre société les partage."
        )
    if r.get("tables_laissees"):
        morceaux.append(
            "Données laissées telles quelles, à signaler à l'équipe Martine : "
            + ", ".join(r["tables_laissees"])
            + "."
        )
    if not r.get("vierge"):
        morceaux.append("Attention : Martine ne voit pas encore la société comme vide.")
    return " ".join(morceaux)
