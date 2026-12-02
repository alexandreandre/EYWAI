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

Jamais une vraie paie : refus si la société a un bulletin (même en brouillon),
une DSN préparée ou envoyée, une saisie du mois, une avance ou un acompte, une
saisie sur salaire ou un prêt. La garde est refaite juste avant chaque essai de
retrait des fiches (un bulletin part avec sa fiche : clé en cascade). Seuls les
comptes des salariés du lot (adresse technique @dsn-import.eywai.fr) sont
supprimés ; les accès et droits des autres comptes restent, et une équipe qui
porte leurs droits aussi.

Ordre (celui de la remise à vide faite à la main le 02/12) : bascule ; fichiers
(stockage, cumuls écrits sur le disque du conteneur) ; lignes de la société (les
fiches d'abord, les clés étrangères par essais successifs) ; accès, profils et
comptes du lot ; identité de la société. Le lot passe « en cours » par une
écriture conditionnelle (une seconde annulation simultanée est refusée) et
« annulé » en tout dernier : une annulation interrompue se relance, et un lot
annulé ne se valide plus (`refuser_un_lot_annule`).
"""

from __future__ import annotations

import unicodedata
import uuid
from collections.abc import Iterable, Mapping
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
FICHES = "employees"
EQUIPES = "teams"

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
#: Une validation « en cours » plus vieille que ça s'est arrêtée sans finir.
DUREE_MAX_VALIDATION = timedelta(minutes=30)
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

RAISON_SANS_PHOTO = (
    "Ce dépôt a été validé avant le 02/12, sans l'état d'avant de la société : Martine ne "
    "sait pas l'annuler depuis l'écran. Demandez à Alexandre."
)
RAISON_SANS_ETAT_D_AVANT = (
    "Martine n'a pas l'état d'avant de la société pour ce dépôt (arrêté avant de le prendre) : "
    "il ne s'annule pas depuis l'écran. Demandez à Alexandre."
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
    return {str(i) for i in ids if i}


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
    if annulation.get("etat") == FAITE:
        quand = _date_en_clair(annulation.get("le"))
        return f"Ce dépôt est déjà annulé{f' (le {quand})' if quand else ''}."
    if annulation.get("etat") == EN_COURS:
        debut = _instant(annulation.get("debut"))
        if debut is not None and _maintenant() - debut < DUREE_MAX_EN_COURS:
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


def _plus_recents(batch: Mapping[str, Any], lots: Iterable[Mapping[str, Any]]) -> List[Mapping[str, Any]]:
    """Les lots validés (non annulés) qui ont écrit après celui-ci dans sa société."""
    societe = societe_du_depot(batch)
    debut = _instant(batch.get("created_at"))
    return sorted(
        (
            l
            for l in lots
            if str(l.get("id")) != str(batch.get("id"))
            and l.get("status") == "committed"
            and not lot_annule(l)
            and societe in societes_ecrites(l)
            and (debut is None or (_instant(l.get("created_at")) or debut) > debut)
        ),
        key=lambda l: str(l.get("created_at") or ""),
        reverse=True,
    )


def _raison_d_ordre(batch: Mapping[str, Any], lots: List[Mapping[str, Any]]) -> Optional[str]:
    """Seul le dernier dépôt d'une société s'annule : l'ordre dans lequel défaire."""
    recents = _plus_recents(batch, lots)
    if not recents:
        return None
    dernier = recents[0]
    quand = _date_en_clair(dernier.get("created_at")) or "plus récent"
    raison_du_dernier = _raison_du_lot(dernier) or _raison_d_ordre(dernier, lots)
    debut = (
        f"Un dépôt plus récent (le {quand}) a écrit dans cette société : seul le dernier "
        "dépôt s'annule."
    )
    if raison_du_dernier:
        return (
            f"{debut} Celui du {quand} ne s'annule pas depuis l'écran ({raison_du_dernier.rstrip('.')}) : "
            "demandez à Alexandre."
        )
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
    raison = _raison_du_lot(batch) or _raison_d_ordre(batch, list(lots))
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
    comptes: List[str] = field(default_factory=list)
    acces_gardes: int = 0
    nom_avant: Optional[str] = None
    lignes: Dict[str, Optional[List[str]]] = field(default_factory=dict)
    decompte: Dict[str, int] = field(default_factory=dict)
    laissees: List[str] = field(default_factory=list)
    equipes_gardees: List[str] = field(default_factory=list)

    def refuser(self, message: str) -> "Examen":
        self.refus = message
        return self


def _rien_n_est_retire(phrase: str) -> str:
    return f"{phrase} : on ne défait jamais une paie. Rien n'a été retiré."


def _salaries_du_lot(batch_id: str) -> set[str]:
    """Les fiches que le lot a créées ou reconnues, d'après ses éléments validés."""
    return {
        str(i.get("target_id"))
        for i in repo.list_items(batch_id)
        if i.get("item_type") == "employee" and i.get("target_id") and i.get("status") == "committed"
    }


def _nom(salarie: Mapping[str, Any]) -> str:
    return f"{salarie.get('first_name') or ''} {salarie.get('last_name') or ''}".strip() or "sans nom"


def _initiales(salarie: Mapping[str, Any]) -> str:
    return "".join(str(salarie.get(k) or "?")[:1].upper() for k in ("first_name", "last_name"))


def _est_un_compte_de_l_import(email: Optional[str]) -> bool:
    return str(email or "").strip().lower().endswith(DOMAINE_IMPORT)


def examiner(
    batch: Dict[str, Any], perimetre: Optional[PerimetreImport] = None, *, inventaire: bool = True
) -> Examen:
    """Ce que l'annulation de ce lot retirerait, ou pourquoi elle est refusée.
    Lecture seule."""
    examen = Examen(batch=batch)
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
        l for l in valides
        if str(l.get("id")) != lot_id and not lot_annule(l) and company_id in societes_ecrites(l)
    ]
    if plus_anciens:
        quand = _date_en_clair(plus_anciens[0].get("created_at"))
        return examen.refuser(
            f"Un dépôt plus ancien{f' (le {quand})' if quand else ''} a aussi écrit dans cette "
            "société : Martine ne sait pas séparer ce que chacun a créé. Rien n'a été retiré."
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
        logger.exception("Salariés de %s illisibles", company_id)
        return examen.refuser(
            "Martine n'a pas pu lire les salariés de la société : rien n'a été retiré. "
            "Recommencez dans quelques minutes."
        )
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
        dict(s)
        for s in ((annulation_du_lot(batch).get("a_retirer") or {}).get("salaries") or [])
        if isinstance(s, Mapping)
    ]
    presents = {str(s.get("id")) for s in examen.salaries}
    examen.salaries += [s for s in deja_notes if str(s.get("id")) not in presents]

    comptes = sorted({str(s["user_id"]) for s in examen.salaries if s.get("user_id")})
    autres = sorted({str(a.get("user_id")) for a in acces if a.get("user_id")} - set(comptes))
    reels, gardes = 0, 0
    try:
        for user_id in comptes:
            email = repo.email_du_compte(user_id)
            if email is not None and not _est_un_compte_de_l_import(email):
                reels += 1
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
    examen.acces_gardes = gardes

    if inventaire:
        try:
            _inventaire(examen)
        except PhotoIncomplete as illisibles:
            return examen.refuser(
                f"Martine n'a pas pu lire {len(illisibles.tables)} table(s) de la société "
                f"({', '.join(illisibles.tables[:5])}) : rien n'a été retiré. Recommencez dans "
                "quelques minutes."
            )
        except Exception:  # noqa: BLE001
            logger.exception("Inventaire de %s illisible", company_id)
            return examen.refuser(
                "Martine n'a pas pu lire ce que le dépôt a créé : rien n'a été retiré. "
                "Recommencez dans quelques minutes."
            )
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
        "lignes_a_retirer": dict(sorted(examen.decompte.items(), key=lambda t: (-t[1], t[0]))),
        "equipes_gardees": len(examen.equipes_gardees),
        "tables_laissees": list(examen.laissees),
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


def _retirer_les_fichiers(examen: Examen) -> Dict[str, int]:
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
        ids = examen.lignes.get(table)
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


class PaieApparue(AnnulationRefusee):
    """La garde refaite juste avant de retirer les fiches a trouvé une paie."""


def _retirer_les_lignes(examen: Examen) -> Dict[str, int]:
    cid = str(examen.company_id)
    a_retirer = examen.lignes
    salaries = [str(s["id"]) for s in examen.salaries if s.get("id")]
    for table in TABLES_PAR_SALARIE:
        try:
            repo.retirer_par_salarie(table, salaries)
        except Exception:  # noqa: BLE001 - la fiche les emporte (clé en cascade)
            logger.warning("Annulation : %s non retirée par salarié", table)
    # Les fiches d'abord, juste après la garde : elles emportent la plupart de leurs
    # lignes avec elles, et le moins de temps possible sépare la garde du retrait.
    restantes = sorted(a_retirer, key=lambda t: t != FICHES)
    retirees: Dict[str, int] = {}
    for _ in range(ESSAIS):
        erreurs: Dict[str, str] = {}
        for table in restantes:
            if table == FICHES:
                # Un bulletin part avec sa fiche (clé en cascade) : la garde est
                # refaite juste avant chaque essai.
                refus = _garde_de_paie(cid)
                if refus:
                    raise PaieApparue(refus)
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
    `AnnulationRefusee` ou `AnnulationInterrompue`."""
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
    precedente = annulation_du_lot(batch) or None
    debut = _maintenant().isoformat()
    notes = {
        "salaries": [
            {k: s.get(k) for k in ("id", "user_id", "employee_folder_name")} for s in examen.salaries
        ]
    }
    _commencer(
        batch,
        {"etat": EN_COURS, "debut": debut, "par": user_id, "jeton": uuid.uuid4().hex, "a_retirer": notes},
    )

    etape = "gardes"
    bilan: Dict[str, Any] = {}
    try:
        # Garde refaite avant la première écriture ; puis avant chaque essai sur les fiches.
        refus = _garde_de_paie(cid)
        if refus:
            raise AnnulationRefusee(refus)
        etape = "bascule"
        bilan["bascule"] = _retirer_la_bascule(examen)
        etape = "fichiers"
        bilan.update(_retirer_les_fichiers(examen))
        etape = "lignes"
        bilan["lignes"] = _retirer_les_lignes(examen)
        etape = "comptes"
        supprimes = sum(1 for uid in examen.comptes if repo.retirer_le_compte_importe(uid, cid))
        bilan["comptes"] = supprimes
        bilan["comptes_gardes_ailleurs"] = len(examen.comptes) - supprimes
        etape = "identite"
        identite = dict((examen.photo or {}).get("identite") or {})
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
            "tables_laissees": list(examen.laissees),
            "equipes_gardees": len(examen.equipes_gardees),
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
        if etape == "gardes":
            # Rien n'a été retiré : le lot redevient tel qu'avant ce clic.
            _marquer(batch_id, precedente)
            raise
        cause = refus_tardif.message.replace(" Rien n'a été retiré.", "")
        message = (
            f"{cause} L'annulation s'est arrêtée avant de retirer les salariés : une partie de ce "
            "que le dépôt avait créé (reprise de la paie, fichiers) est déjà retirée, la société "
            "garde son nom de la DSN. Le dépôt ne s'annule plus depuis l'écran : demandez à Alexandre."
        )
        _marquer(
            batch_id,
            {"etat": INTERROMPUE, "etape": etape, "message": message, "le": _maintenant().isoformat(),
             "a_retirer": notes},
        )
        raise AnnulationRefusee(message) from refus_tardif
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
        f"{r.get('comptes_retires', 0)} compte(s) du dépôt retirés, avec leurs absences, "
        "sorties et cumuls"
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
    if r.get("dossiers_partages"):
        morceaux.append(
            f"{r['dossiers_partages']} dossier(s) de cumuls sur le disque laissé(s) : un homonyme d'une "
            "autre société les partage."
        )
    if r.get("tables_laissees"):
        morceaux.append(
            "Données d'avant le dépôt laissées telles quelles, à signaler à l'équipe Martine : "
            + ", ".join(r["tables_laissees"])
            + "."
        )
    if not r.get("vierge"):
        morceaux.append("Attention : Martine ne voit pas encore la société comme vide.")
    return " ".join(morceaux)
