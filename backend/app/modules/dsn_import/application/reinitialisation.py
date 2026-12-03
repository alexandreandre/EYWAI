"""Réinitialiser une société de test (décision du 02/12/2026 au soir).

Les experts-comptables et la RH du client essaient Martine dans des sociétés de
test (`companies.societe_de_test`) : dépôts de DSN, paies, DSN de test. « Annuler
ce dépôt » ne défait jamais une paie ; une société de test, elle, se remet
entièrement à vide, pour recommencer. Aucune raison légale de garder quoi que ce
soit : ce n'est la paie de personne.

Seulement pour une société marquée « société de test » : sinon refus, rien n'est
lu au-delà de la marque (« Réservé aux sociétés de test »).

Ce qui part : les salariés, les bulletins (brouillons et validés), les DSN de
test, les saisies, absences, avances, prêts et saisies sur salaire, les
documents et les fichiers du stockage, les cumuls écrits sur le disque du
conteneur, la reprise de la paie, toutes les autres lignes des tables de la
société, les dépôts DSN de son historique, les comptes à l'adresse technique de
l'import (@dsn-import.eywai.fr) qui n'ont pas d'accès ailleurs, l'accès à cette
société des autres comptes de salariés retirés (vraie adresse, rôle salarié : le
compte reste), et l'identité (SIRET, adresse, NAF, convention, taux, réglages),
comme le script de remise à vide du 02/12. Le nom redevient celui d'avant le
premier dépôt qui a rempli la société (photo du plus ancien lot), sinon il reste.
Ce qui reste : la marque « société de test » (colonnes `societe_de_test*`,
jamais touchées), le logo et le groupe ; les accès et droits des RH,
administrateurs et expert-comptable, et une équipe qui porte leurs droits ; le
journal des actions et les demandes d'assistance. Un dépôt qui a aussi écrit
dans une autre société reste dans l'historique, noté « société réinitialisée »
(il n'y compte plus).

Même mécanique qu'« Annuler ce dépôt » (`annulation_depot.py`) : tout est lu
avant d'écrire (lignes, chemins des fichiers, comptes), et noté dans une marque
sur la société (`settings.reinitialisation`) posée par une écriture
conditionnelle ; les fiches d'abord, la garde des bulletins en cours de calcul
refaite juste avant chaque essai, puis le reste par essais successifs (clés
étrangères) ; les fichiers ; les comptes ; les dépôts ; l'identité en dernier
(elle efface la marque). Arrêtée en route, la réinitialisation dit ce qu'elle a
déjà retiré, et un nouveau clic finit le travail.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from app.core.logging import get_logger
from app.modules.dsn_import.application import annulation_depot as ad
from app.modules.dsn_import.application.annulation_depot import (
    EN_COURS,
    INTERROMPUE,
    AnnulationInterrompue,
    AnnulationRefusee,
    PhotoIncomplete,
    confirmation_valide,
    est_une_societe_de_test,
    liste_en_clair,
)
from app.modules.dsn_import.application.cumuls import delete_cumuls_file
from app.modules.dsn_import.application.perimetre import PerimetreImport
from app.modules.dsn_import.infrastructure import repository as repo
from app.modules.dsn_import.infrastructure.tables_de_la_societe import (
    TABLES_DE_LA_SOCIETE,
    TABLES_SANS_ID,
)

logger = get_logger("modules.dsn_import.reinitialisation")

#: La marque du travail en cours, dans `companies.settings` (effacée à la fin).
CLE_MARQUE = "reinitialisation"

#: Ce qui n'est jamais vidé : la société elle-même, les comptes et leurs droits
#: (traités compte par compte), la trace et l'assistance.
TABLES_GARDEES = frozenset(
    {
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
FICHES = ad.FICHES
EQUIPES = ad.EQUIPES

#: Les rôles dont l'accès à la société reste, même quand la fiche salarié du compte
#: part : administrateur, RH (l'expert-comptable a ce rôle), collaborateur RH.
ROLES_GARDES = ("admin", "rh", "collaborateur_rh")

#: Les colonnes de `companies` remises à vide (état d'une société vierge, comme le
#: script de remise à vide du 02/12). Jamais touchés : id, dates, état actif,
#: groupe, logo, abonnement, marque (`societe_de_test`, `societe_de_test_creee_par`).
#: Le nom et `raison_sociale` prennent le nom rendu (`nom_a_rendre`).
IDENTITE_VIDE: Dict[str, Any] = {
    "siret": None,
    "siren": None,
    "nic": None,
    "code_naf": None,
    "naf_ape": None,
    "legal_form": None,
    "phone": None,
    "email": None,
    "website": None,
    "urssaf_number": None,
    "collective_agreement": None,
    "idcc": None,
    "adresse_rue": None,
    "adresse_code_postal": None,
    "adresse_ville": None,
    "paie_jour_de_fin": None,
    "paie_occurrence": None,
    "taux_at_mp": None,
    "taux_vm": None,
    "taux_fnal": None,
    "effectif": 0,
    "settings": {},
    "dsn_sync_mode": None,
    "service_sante_travail_nom": None,
    "service_sante_travail_adresse_rue": None,
    "service_sante_travail_adresse_code_postal": None,
    "service_sante_travail_adresse_ville": None,
    "service_sante_travail_telephone": None,
    "service_sante_travail_email": None,
    "nom_signataire_rh": None,
    "qualite_signataire_rh": None,
}

#: Les dossiers de stockage rangés sous `{société}/` (relevé du 02/12).
BUCKETS_DE_LA_SOCIETE = (
    "payslips",
    "creation_compte",
    "generated_documents",
    "contracts",
    "piece_identite",
    "document_templates",
    "schedule-imports",
    "promotion_documents",
    "recruitment-cvs",
    "recruitment-audio",
    "training-certificates",
    "collective_agreement_rules",
    "annual_reviews",
    "certifications",
    "employee_loan_contracts",
)
#: Les dossiers rangés sous `{salarié}/`.
BUCKETS_PAR_SALARIE = ("advance_payments", "expense_receipts", "salary_certificates")
#: Documents rangés par ligne, en plus de ceux de l'annulation.
DOCUMENTS_EN_PLUS = (
    ("salary_advance_payments", ("proof_file_path",), "advance_payments"),
    ("cse_bdes_documents", ("file_path",), "cse-documents"),
)

#: Ce que l'écran nomme à part (le reste : « autres lignes »).
DOCUMENTS = ("generated_documents", "employee_documents", "exit_documents", "salary_certificates", "contracts")
NOMMEES = frozenset(
    {
        FICHES,
        "payslips",
        "dsn_transmissions",
        "monthly_inputs",
        "absence_requests",
        "salary_advances",
        "employee_loans",
        "salary_seizures",
        ad.BASCULE,
        *DOCUMENTS,
    }
)

RESERVE = (
    "Réservé aux sociétés de test : « {nom} » n'en est pas une, elle ne se remet jamais à vide. "
    "Pour défaire un dépôt de DSN, utilisez « Annuler ce dépôt » dans l'historique. "
    "Rien n'a été retiré."
)

#: Ce que l'étape en cours a pu retirer en partie quand le serveur s'est arrêté.
EN_PARTIE = {
    "lignes": "une partie des salariés et des données de la société",
    "fichiers": "une partie des fichiers",
    "comptes": "une partie des comptes de l'import et des accès des salariés",
    "lots": "une partie des dépôts DSN de l'historique",
    "identite": "peut-être l'identité de la société",
}
ETAPES = {
    "gardes": "vérification",
    "lignes": "salariés et données de la société",
    "fichiers": "fichiers",
    "comptes": "comptes et accès des salariés",
    "lots": "dépôts DSN de l'historique",
    "identite": "identité de la société",
}
DEJA_LES_SALARIES = "les salariés et leurs données (bulletins compris)"
DEJA_DES_DONNEES = "des données de la société"
DEJA_LES_FICHIERS = "les fichiers de la société"
DEJA_LES_COMPTES = "les comptes de l'import et les accès des salariés retirés"
DEJA_LES_LOTS = "les dépôts DSN de l'historique"
IDENTITE = "l'identité de la société"


class ReinitialisationRefusee(AnnulationRefusee):
    """Refus, avec la phrase à montrer."""


class ReinitialisationInterrompue(AnnulationInterrompue):
    """Une étape a échoué après le début : la phrase dit où, et qu'on peut relancer."""


# --- La marque ---------------------------------------------------------------------


def marque_de_la_societe(societe: Mapping[str, Any] | None) -> Dict[str, Any]:
    reglages = (societe or {}).get("settings")
    marque = reglages.get(CLE_MARQUE) if isinstance(reglages, Mapping) else None
    return dict(marque) if isinstance(marque, Mapping) else {}


def deja_retire(marque: Mapping[str, Any]) -> List[str]:
    """Ce qu'une réinitialisation arrêtée a déjà retiré ; pour un « en cours »
    abandonné, l'étape où elle s'est arrêtée compte comme commencée."""
    if ad.etat_de_l_annulation(marque) != INTERROMPUE:
        return []
    deja = list(marque.get("deja_retire") or [])
    if marque.get("etat") == EN_COURS and EN_PARTIE.get(marque.get("etape") or ""):
        deja.append(EN_PARTIE[marque["etape"]])
    return deja


def phrase_en_suspens(marque: Mapping[str, Any]) -> Optional[str]:
    etat = ad.etat_de_l_annulation(marque)
    if etat == EN_COURS:
        return "Réinitialisation en cours…"
    if etat != INTERROMPUE:
        return None
    if marque.get("etat") == INTERROMPUE and marque.get("message"):
        return str(marque["message"])
    deja = deja_retire(marque)
    return (
        "La réinitialisation s'est arrêtée sans finir (serveur interrompu)"
        + (f" : elle a déjà retiré {liste_en_clair(deja)}" if deja else "")
        + ". Relancez « Réinitialiser cette société de test » pour finir le travail."
    )


def _suite_d_un_arret(message: str, deja: List[str]) -> str:
    """Jamais « rien n'a été retiré » après un arrêt en route : ce qui l'a été, et
    que relancer finit le travail."""
    if not deja:
        return message
    message = message.replace(" : rien n'a été retiré.", ".").replace(" Rien n'a été retiré.", "").strip()
    return (
        f"{message} Une réinitialisation arrêtée a déjà retiré {liste_en_clair(deja)} : "
        "relancez « Réinitialiser cette société de test » pour finir le travail."
    )


def _marquer(company_id: str, marque: Optional[Dict[str, Any]]) -> None:
    """N'écrit que la clé `reinitialisation` des réglages (None : la retire), sur
    une relecture stricte de la société, par une écriture conditionnelle."""
    for _ in range(3):
        societe = repo.lire_la_societe(company_id)
        if not societe:
            raise LookupError("Société introuvable")
        reglages = dict(societe.get("settings") or {})
        if marque is None:
            reglages.pop(CLE_MARQUE, None)
        else:
            reglages[CLE_MARQUE] = marque
        if repo.maj_de_la_societe_si_inchangee(company_id, {"settings": reglages}, societe.get("updated_at")):
            return
    raise RuntimeError("la société change sans cesse : marque non écrite")


# --- L'examen ----------------------------------------------------------------------


@dataclass
class Examen:
    company_id: str
    societe: Dict[str, Any] = field(default_factory=dict)
    refus: Optional[str] = None
    marque: Dict[str, Any] = field(default_factory=dict)
    deja_retire: List[str] = field(default_factory=list)
    #: Les fiches (et celles qu'une réinitialisation arrêtée avait notées).
    salaries: List[Dict[str, Any]] = field(default_factory=list)
    #: Les identifiants lus, table par table (chemins des documents).
    ids: Dict[str, List[str]] = field(default_factory=dict)
    #: Ce qui part : None, toutes les lignes de la société ; sinon ces lignes.
    lignes: Dict[str, Optional[List[str]]] = field(default_factory=dict)
    decompte: Dict[str, int] = field(default_factory=dict)
    bulletins_valides: int = 0
    bulletins_brouillons: int = 0
    comptes: List[str] = field(default_factory=list)
    comptes_ailleurs: List[str] = field(default_factory=list)
    #: Comptes de salariés retirés, à une vraie adresse : leur accès ici part, eux restent.
    acces_retires: List[str] = field(default_factory=list)
    acces_gardes: int = 0
    #: Le nom que la société reprend (celui d'avant le premier dépôt, sinon l'actuel).
    nom_rendu: str = ""
    equipes_gardees: List[str] = field(default_factory=list)
    lots: List[str] = field(default_factory=list)
    lots_partages: List[str] = field(default_factory=list)
    plan: Dict[str, Any] = field(default_factory=dict)

    def refuser(self, message: str) -> "Examen":
        self.refus = _suite_d_un_arret(message, self.deja_retire)
        return self


def _societes_du_lot(lot: Mapping[str, Any]) -> set[str]:
    """Où un lot a écrit, ou voulait écrire (aperçu non validé compris)."""
    summary = lot.get("summary") or {}
    ids = set(ad.societes_ecrites(lot))
    remplie = (summary.get("remplit_la_societe_active") or {}).get("company_id")
    ids |= {str(c) for c in [summary.get("target_company_id"), remplie] if c}
    ids |= {str(c) for c in (summary.get("sirets_resolus") or {}).values() if c}
    return ids - {str(c) for c in summary.get("societes_reinitialisees") or []}


def nom_a_rendre(company_id: str, lots: List[Mapping[str, Any]]) -> Optional[str]:
    """Le nom de la société avant le premier dépôt qui l'a remplie : celui de la
    photo du plus ancien lot pris sur elle ; None s'il n'y en a pas."""
    photos = []
    for lot in lots:
        summary = lot.get("summary") or {}
        photo = summary.get(ad.CLE_PHOTO) or {}
        nom = (photo.get("identite") or {}).get("company_name")
        reinitialisees = {str(c) for c in summary.get("societes_reinitialisees") or []}
        if nom and str(photo.get("company_id") or "") == company_id and company_id not in reinitialisees:
            photos.append((str(photo.get("prise_le") or lot.get("created_at") or ""), str(nom)))
    return min(photos)[1] if photos else None


def _relire(message: str) -> str:
    return f"{message} : rien n'a été retiré. Recommencez dans quelques minutes."


def examiner(
    company_id: str, perimetre: Optional[PerimetreImport] = None, *, fichiers: bool = True
) -> Examen:
    """Ce que la réinitialisation retirerait, ou pourquoi elle est refusée.
    Lecture seule. `LookupError` : société hors du périmètre ou inexistante."""
    cid = str(company_id or "")
    restreint = perimetre if perimetre is not None and not perimetre.super_admin else None
    if not cid or (restreint is not None and not restreint.couvre(cid)):
        raise LookupError("Société introuvable")
    examen = Examen(company_id=cid)
    try:
        societe = repo.lire_la_societe(cid)
    except Exception:  # noqa: BLE001
        logger.exception("Société %s illisible", cid)
        return examen.refuser(_relire("Martine n'a pas pu lire la société"))
    if not societe:
        raise LookupError("Société introuvable")
    examen.societe = dict(societe)
    if not est_une_societe_de_test(societe):
        return examen.refuser(RESERVE.format(nom=societe.get("company_name") or "cette société"))
    examen.marque = marque_de_la_societe(societe)
    if ad.etat_de_l_annulation(examen.marque) == EN_COURS:
        return examen.refuser(
            "Une réinitialisation de cette société est déjà en cours : patientez une minute, "
            "puis rouvrez cette page."
        )
    examen.deja_retire = deja_retire(examen.marque)
    notes = examen.marque.get("a_retirer") or {}

    # Les dépôts de l'historique : un dépôt en cours de validation refuse.
    try:
        lots = repo.lots_et_leurs_societes()
    except Exception:  # noqa: BLE001
        logger.exception("Lots illisibles")
        return examen.refuser(_relire("Martine n'a pas pu lire les dépôts de DSN de la société"))
    examen.nom_rendu = str(notes.get("nom_rendu") or "") or nom_a_rendre(cid, lots) or str(
        societe.get("company_name") or ""
    )
    for lot in lots:
        societes = _societes_du_lot(lot)
        if cid not in societes:
            continue
        if lot.get("status") == "committing" and not ad._validation_bloquee(lot):
            return examen.refuser(
                "Un dépôt de DSN est en cours de validation dans cette société : attendez qu'il "
                "finisse. Rien n'a été retiré."
            )
        (examen.lots_partages if societes - {cid} else examen.lots).append(str(lot["id"]))
    examen.lots = sorted({*examen.lots, *(str(i) for i in notes.get("lots") or [])} - set(examen.lots_partages))

    # Les salariés, les accès, les comptes.
    try:
        salaries = repo.salaries_de_la_societe(cid)
        acces = repo.acces_de_la_societe(cid)
    except Exception:  # noqa: BLE001
        logger.exception("Salariés ou accès de %s illisibles", cid)
        return examen.refuser(_relire("Martine n'a pas pu lire les salariés ou les accès de la société"))
    examen.salaries = [dict(s) for s in salaries]
    presents = {str(s.get("id")) for s in examen.salaries}
    examen.salaries += [
        dict(s)
        for s in notes.get("salaries") or []
        if isinstance(s, Mapping) and str(s.get("id")) not in presents
    ]
    refus = _garde_des_verrous(examen)
    if refus:
        return examen.refuser(refus)
    avec_acces = {str(a["user_id"]) for a in acces if a.get("user_id")}
    roles = {str(a["user_id"]): str(a.get("role") or "") for a in acces if a.get("user_id")}
    des_salaries = {str(s["user_id"]) for s in examen.salaries if s.get("user_id")}
    candidats = avec_acces | des_salaries | {str(u) for u in notes.get("comptes") or []}
    try:
        for user_id in sorted(candidats):
            email = repo.email_du_compte(user_id)
            if email is None or ad._est_un_compte_de_l_import(email):
                examen.comptes.append(user_id)
                if repo.a_un_acces_ailleurs(user_id, cid):
                    examen.comptes_ailleurs.append(user_id)
            elif user_id not in avec_acces:
                continue
            elif user_id in des_salaries and roles.get(user_id) not in ROLES_GARDES:
                # Le salarié part : son accès à cette société aussi ; son compte reste.
                examen.acces_retires.append(user_id)
            else:
                examen.acces_gardes += 1
    except Exception:  # noqa: BLE001
        logger.exception("Comptes de %s illisibles", cid)
        return examen.refuser(_relire("Martine n'a pas pu lire les comptes de la société"))

    try:
        _inventaire(examen)
        if fichiers:
            examen.plan = _lire_les_fichiers(examen)
    except PhotoIncomplete as illisibles:
        return examen.refuser(
            _relire(f"Martine n'a pas pu lire {len(illisibles.tables)} table(s) de la société")
        )
    except Exception:  # noqa: BLE001
        logger.exception("Inventaire de %s illisible", cid)
        return examen.refuser(_relire("Martine n'a pas pu lire ce que contient la société"))
    return examen


def _garde_des_verrous(examen: Examen) -> Optional[str]:
    """Un bulletin en cours de calcul (verrou non expiré) pour un salarié : refus."""
    ids = sorted({str(s["id"]) for s in examen.salaries if s.get("id")})
    try:
        actifs = repo.verrous_de_generation_actifs(ids)
    except Exception:  # noqa: BLE001
        logger.exception("Verrous de génération illisibles pour %s", examen.company_id)
        return _relire("Martine n'a pas pu vérifier qu'aucun bulletin n'est en cours de calcul")
    if actifs:
        return (
            "Un bulletin est en cours de calcul pour un salarié de la société : attendez une "
            "minute, puis recommencez. Rien n'a été retiré."
        )
    return None


def _inventaire(examen: Examen) -> None:
    """Table par table, ce qui part : toutes les lignes de la société, sauf les
    fiches (celles lues : la garde les vise) et une équipe qui porte les droits
    d'un compte gardé."""
    cid = examen.company_id
    tables = [t for t in TABLES_DE_LA_SOCIETE if t not in TABLES_GARDEES]
    for table, lu in ad._lire_les_tables(cid, tables).items():
        if table in TABLES_SANS_ID:
            if lu:
                examen.lignes[table] = None
                examen.decompte[table] = int(lu)
            continue
        if lu:
            examen.ids[table] = list(lu)
            examen.lignes[table] = None
            examen.decompte[table] = len(lu)
    fiches = sorted({*examen.ids.get(FICHES, []), *(str(s["id"]) for s in examen.salaries if s.get("id"))})
    if fiches:
        examen.lignes[FICHES] = fiches
    equipes = examen.ids.get(EQUIPES) or []
    if equipes:
        examen.equipes_gardees = repo.equipes_avec_des_droits(cid, equipes, examen.comptes)
        reste = [e for e in equipes if e not in set(examen.equipes_gardees)]
        if reste:
            examen.lignes[EQUIPES] = reste
            examen.decompte[EQUIPES] = len(reste)
        else:
            examen.lignes.pop(EQUIPES, None)
            examen.decompte.pop(EQUIPES, None)
    if examen.decompte.get("payslips"):
        bulletins = repo.bulletins_de_la_societe(cid)
        examen.bulletins_brouillons = sum(1 for b in bulletins if ad._est_un_brouillon(b))
        examen.bulletins_valides = len(bulletins) - examen.bulletins_brouillons


def _lire_les_fichiers(examen: Examen) -> Dict[str, Any]:
    """Avant toute écriture : les dossiers de la société dans le stockage, ceux de
    chaque salarié, les documents nommés par les lignes, et les dossiers de cumuls
    du disque (un dossier qu'un homonyme d'une autre société partage reste)."""
    cid = examen.company_id
    taches = [(b, cid) for b in BUCKETS_DE_LA_SOCIETE] + [("exports", f"exports/{cid}")]
    for s in examen.salaries:
        if s.get("id"):
            taches += [(b, str(s["id"])) for b in BUCKETS_PAR_SALARIE]
            taches.append(("exit_documents", f"employees/{s['id']}"))
    with ThreadPoolExecutor(max_workers=ad.LECTURES_SIMULTANEES) as lecteurs:
        listes = list(lecteurs.map(lambda t: repo.fichiers_du_dossier(*t), taches))
    fichiers: Dict[str, set[str]] = {}
    for (bucket, _prefixe), chemins in zip(taches, listes):
        if chemins:
            fichiers.setdefault(bucket, set()).update(chemins)
    for table, colonnes, bucket in (*ad.DOCUMENTS_PAR_LIGNE, *DOCUMENTS_EN_PLUS):
        ids = examen.ids.get(table)
        if not ids:
            continue
        for colonne in colonnes:
            fichiers.setdefault(bucket, set()).update(repo.chemins_des_documents(table, colonne, cid, ids))
    retires = {str(s.get("id")) for s in examen.salaries}
    dossiers, partages = [], 0
    for dossier in sorted({str(s["employee_folder_name"]) for s in examen.salaries if s.get("employee_folder_name")}):
        if set(repo.salaries_du_dossier(dossier)) - retires:
            partages += 1
        else:
            dossiers.append(dossier)
    return {
        "fichiers": {b: sorted(c) for b, c in fichiers.items() if c},
        "dossiers": dossiers,
        "dossiers_partages": partages,
    }


def _fusionner(plan: Mapping[str, Any], notes: Mapping[str, Any]) -> Dict[str, Any]:
    """Le plan des fichiers de ce clic, plus ceux qu'une réinitialisation arrêtée
    avait lus (une fiche déjà retirée ne dit plus où étaient ses documents)."""
    fichiers = {b: set(c) for b, c in (plan.get("fichiers") or {}).items()}
    for bucket, chemins in (notes.get("fichiers") or {}).items():
        fichiers.setdefault(bucket, set()).update(chemins or [])
    return {
        "fichiers": {b: sorted(c) for b, c in fichiers.items() if c},
        "dossiers": sorted(plan.get("dossiers") or []),
        "dossiers_partages": int(plan.get("dossiers_partages") or 0),
    }


# --- Ce que l'écran dit ----------------------------------------------------------


def _n(n: int, singulier: str, pluriel: str) -> str:
    return f"{n} {singulier if n == 1 else pluriel}"


def _nombre_de_fichiers(plan: Mapping[str, Any]) -> int:
    return sum(len(c) for c in (plan.get("fichiers") or {}).values())


def comptes_du_resume(examen: Examen) -> Dict[str, int]:
    d = examen.decompte
    nommees = sum(n for t, n in d.items() if t in NOMMEES)
    return {
        "salaries": len([s for s in examen.salaries if s.get("id")]),
        "bulletins": d.get("payslips", 0),
        "bulletins_valides": examen.bulletins_valides,
        "bulletins_brouillons": examen.bulletins_brouillons,
        "dsn": d.get("dsn_transmissions", 0),
        "saisies": d.get("monthly_inputs", 0),
        "absences": d.get("absence_requests", 0),
        "avances": d.get("salary_advances", 0),
        "prets": d.get("employee_loans", 0),
        "saisies_sur_salaire": d.get("salary_seizures", 0),
        "documents": sum(d.get(t, 0) for t in DOCUMENTS),
        "fichiers": _nombre_de_fichiers(examen.plan),
        "cumuls": len(examen.plan.get("dossiers") or []),
        "lots": len(examen.lots),
        "lots_gardes": len(examen.lots_partages),
        "comptes": len(examen.comptes) - len(examen.comptes_ailleurs),
        "comptes_gardes_ailleurs": len(examen.comptes_ailleurs),
        "acces_retires": len(examen.acces_retires),
        "acces_gardes": examen.acces_gardes,
        "equipes_gardees": len(examen.equipes_gardees),
        "autres_lignes": sum(d.values()) - nommees,
    }


def ce_qui_part(c: Mapping[str, int], *, bascule: bool) -> List[str]:
    """Ce qui sera retiré, compté, une phrase par point (sans nom de table)."""
    phrases: List[str] = []
    if c["salaries"]:
        ses = "ses" if c["salaries"] == 1 else "leurs"
        phrases.append(
            f"{_n(c['salaries'], 'salarié', 'salariés')}, avec {ses} contrats, absences, sorties, "
            "cumuls et soldes d'ouverture."
        )
    if c["bulletins"]:
        detail = []
        if c["bulletins_valides"]:
            detail.append(_n(c["bulletins_valides"], "validé", "validés"))
        if c["bulletins_brouillons"]:
            detail.append(f"{c['bulletins_brouillons']} en brouillon")
        phrases.append(
            f"{_n(c['bulletins'], 'bulletin de paie', 'bulletins de paie')}"
            + (f" ({liste_en_clair(detail)})" if detail else "")
            + "."
        )
    if c["dsn"]:
        phrases.append(f"{_n(c['dsn'], 'DSN de test préparée', 'DSN de test préparées')} dans Martine.")
    simples = [
        ("saisies", "saisie du mois", "saisies du mois"),
        ("absences", "absence", "absences"),
        ("avances", "avance ou acompte", "avances ou acomptes"),
        ("prets", "prêt", "prêts"),
        ("saisies_sur_salaire", "saisie sur salaire", "saisies sur salaire"),
    ]
    reste = [_n(c[cle], s, p) for cle, s, p in simples if c[cle]]
    if reste:
        phrases.append(liste_en_clair(reste)[:1].upper() + liste_en_clair(reste)[1:] + ".")
    if c["documents"]:
        phrases.append(
            f"{_n(c['documents'], 'document', 'documents')} (attestations, contrats, documents de sortie)."
        )
    if c["fichiers"]:
        phrases.append(
            f"{_n(c['fichiers'], 'fichier', 'fichiers')} du stockage (bulletins en PDF, identifiants, "
            "documents)."
        )
    if c["cumuls"]:
        phrases.append(f"Les cumuls de {_n(c['cumuls'], 'salarié', 'salariés')} écrits sur le disque.")
    if bascule:
        phrases.append("La reprise de la paie.")
    if c["lots"]:
        phrases.append(f"{_n(c['lots'], 'dépôt', 'dépôts')} de DSN de l'historique.")
    if c["comptes"]:
        phrases.append(
            f"{_n(c['comptes'], 'compte salarié', 'comptes salariés')} à l'adresse technique de l'import."
        )
    if c.get("acces_retires"):
        phrases.append(
            f"L'accès à cette société de {_n(c['acces_retires'], 'salarié', 'salariés')} "
            "dont le compte est à sa vraie adresse (le compte reste)."
        )
    if c["autres_lignes"]:
        phrases.append(
            f"{_n(c['autres_lignes'], 'autre ligne', 'autres lignes')} : réglages, planning, "
            "pointages, journaux…"
        )
    phrases.append(
        "L'identité de la société : SIRET, adresse, code NAF, convention collective, taux et réglages."
    )
    return phrases


def ce_qui_reste(c: Mapping[str, int], nom: str, nom_rendu: Optional[str] = None) -> List[str]:
    if nom_rendu and nom_rendu != nom:
        phrases = [
            f"Le nom d'avant le premier dépôt : « {nom} » redevient « {nom_rendu} ». Le logo et la "
            "marque « société de test » restent."
        ]
    else:
        phrases = [f"Le nom « {nom} », le logo et la marque « société de test »."]
    if c["acces_gardes"]:
        phrases.append(
            f"Les accès des RH, administrateurs et expert-comptable ({c['acces_gardes']}), avec leurs droits."
        )
    if c["comptes_gardes_ailleurs"]:
        phrases.append(
            f"{_n(c['comptes_gardes_ailleurs'], 'compte de l’import gardé', 'comptes de l’import gardés')} : "
            "accès à une autre société (seul l'accès à celle-ci est retiré)."
        )
    if c["equipes_gardees"]:
        phrases.append(
            f"{_n(c['equipes_gardees'], 'équipe gardée', 'équipes gardées')} : "
            f"{'elle porte' if c['equipes_gardees'] == 1 else 'elles portent'} les droits d'autres comptes."
        )
    if c["lots_gardes"]:
        phrases.append(
            f"{_n(c['lots_gardes'], 'dépôt de DSN gardé', 'dépôts de DSN gardés')} dans l'historique : "
            "il a aussi écrit dans une autre société (il ne compte plus pour celle-ci)."
        )
    phrases.append("Le journal des actions et les demandes d'assistance.")
    return phrases


def apercu(company_id: str, perimetre: Optional[PerimetreImport] = None) -> Dict[str, Any]:
    """Ce que l'écran annonce avant de confirmer. Lecture seule."""
    examen = examiner(company_id, perimetre)
    nom = str(examen.societe.get("company_name") or "")
    possible = examen.refus is None
    comptes = comptes_du_resume(examen) if possible else None
    return {
        "company_id": examen.company_id,
        "possible": possible,
        "refus": examen.refus,
        "nom": nom,
        "nom_rendu": examen.nom_rendu or nom,
        "societe_de_test": est_une_societe_de_test(examen.societe),
        **(comptes or {}),
        "bascule": bool(examen.decompte.get(ad.BASCULE)),
        "lignes_a_retirer": dict(sorted(examen.decompte.items(), key=lambda t: (-t[1], t[0]))) if possible else {},
        "retire": ce_qui_part(comptes, bascule=bool(examen.decompte.get(ad.BASCULE))) if comptes else [],
        "garde": ce_qui_reste(comptes, nom, examen.nom_rendu) if comptes else [],
        "reinitialisation_en_suspens": phrase_en_suspens(examen.marque),
    }


def est_de_test(company_id: str, perimetre: Optional[PerimetreImport] = None) -> bool:
    """Pour l'écran : l'action s'affiche-t-elle ? (une lecture, sans inventaire)."""
    restreint = perimetre if perimetre is not None and not perimetre.super_admin else None
    if restreint is not None and not restreint.couvre(company_id):
        return False
    return est_une_societe_de_test(repo.find_company_by_id(company_id))


# --- La réinitialisation --------------------------------------------------------


def identite_vide(societe: Mapping[str, Any], nom: Optional[str] = None) -> Dict[str, Any]:
    """Les colonnes de `companies` remises à vide (celles que la table a), le nom
    rendu ; jamais la marque « société de test »."""
    nom = nom or societe.get("company_name")
    identite = {k: v for k, v in IDENTITE_VIDE.items() if k in societe}
    identite["company_name"] = nom
    if "raison_sociale" in societe:
        identite["raison_sociale"] = nom
    identite["settings"] = {}
    return identite


def reinitialiser(
    company_id: str,
    *,
    confirmation: str,
    perimetre: Optional[PerimetreImport] = None,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Remet la société de test à vide. Lève `LookupError`,
    `ReinitialisationRefusee` ou `ReinitialisationInterrompue`."""
    examen = examiner(company_id, perimetre)
    if examen.refus:
        raise ReinitialisationRefusee(examen.refus)
    cid = examen.company_id
    nom = str(examen.societe.get("company_name") or "")
    if not confirmation_valide(confirmation, nom):
        raise ReinitialisationRefusee(
            _suite_d_un_arret(f"Le nom tapé ne correspond pas à « {nom} » : rien n'a été retiré.", examen.deja_retire)
        )
    resume = comptes_du_resume(examen)
    bascule = bool(examen.decompte.get(ad.BASCULE))
    notes_avant = examen.marque.get("a_retirer") or {}
    plan = _fusionner(examen.plan, notes_avant)
    deja_avant = list(examen.deja_retire)
    retire_ici: List[str] = []
    debut = ad._maintenant().isoformat()
    jeton = uuid.uuid4().hex
    # Ce qui sera retiré, noté avant toute écriture : une relance le retrouve.
    notes = {
        "salaries": [{k: s.get(k) for k in ("id", "user_id", "employee_folder_name")} for s in examen.salaries],
        "comptes": sorted(examen.comptes),
        "lots": sorted(examen.lots),
        # Le nom rendu : les lots qui le portent partent avant l'identité.
        "nom_rendu": examen.nom_rendu or nom,
        "fichiers": plan["fichiers"],
    }

    def deja() -> List[str]:
        return [*deja_avant, *(r for r in retire_ici if r not in deja_avant)]

    def marque_en_cours(etape: str) -> Dict[str, Any]:
        return {"etat": EN_COURS, "debut": debut, "depuis": ad._maintenant().isoformat(), "etape": etape,
                "par": user_id, "jeton": jeton, "a_retirer": notes, "deja_retire": deja()}

    reglages = dict(examen.societe.get("settings") or {})
    reglages[CLE_MARQUE] = marque_en_cours("gardes")
    if not repo.maj_de_la_societe_si_inchangee(cid, {"settings": reglages}, examen.societe.get("updated_at")):
        raise ReinitialisationRefusee(
            _suite_d_un_arret(
                "La société vient de changer (une autre réinitialisation, ou un réglage enregistré) : "
                "rien n'a été retiré. Rouvrez la page et recommencez.",
                deja_avant,
            )
        )

    def arret(etape: str, message: str, detail: Optional[str] = None) -> None:
        try:
            _marquer(cid, {"etat": INTERROMPUE, "etape": etape, "message": message, "detail": detail,
                           "le": ad._maintenant().isoformat(), "a_retirer": notes, "deja_retire": deja()})
        except Exception:  # noqa: BLE001 - la marque « en cours » finira « interrompue » seule
            logger.exception("Société %s : l'arrêt n'a pas pu être noté", cid)

    etape = "gardes"
    bilan: Dict[str, Any] = {}
    try:
        refus = _garde_des_verrous(examen)
        if refus:
            raise ReinitialisationRefusee(refus)
        etape = "lignes"
        _marquer(cid, marque_en_cours(etape))
        bilan["lignes"] = ad.retirer_par_essais(
            cid,
            examen.lignes,
            garde_des_fiches=lambda: _garde_des_verrous(examen),
            retire_ici=retire_ici,
            salaries=[str(s["id"]) for s in examen.salaries if s.get("id")],
            note_fiches=DEJA_LES_SALARIES,
            note_autres=DEJA_DES_DONNEES,
        )
        etape = "fichiers"
        _marquer(cid, marque_en_cours(etape))
        bilan["fichiers"] = sum(
            repo.retirer_les_fichiers(bucket, list(chemins)) for bucket, chemins in plan["fichiers"].items()
        )
        bilan["cumuls"] = sum(
            sum(1 for mois in range(1, 13) if delete_cumuls_file(dossier, mois)) for dossier in plan["dossiers"]
        )
        retire_ici.append(DEJA_LES_FICHIERS)
        etape = "comptes"
        _marquer(cid, marque_en_cours(etape))
        statuts = [repo.retirer_le_compte_importe(uid, cid) for uid in examen.comptes]
        acces_retires = sum(
            1 for uid in examen.acces_retires if repo.retirer_l_acces_du_salarie(uid, cid, list(ROLES_GARDES))
        )
        retire_ici.append(DEJA_LES_COMPTES)
        etape = "lots"
        _marquer(cid, marque_en_cours(etape))
        bilan["lots"] = repo.retirer_les_lots(examen.lots) if examen.lots else 0
        for lot_id in examen.lots_partages:
            repo.noter_la_societe_reinitialisee(lot_id, cid)
        retire_ici.append(DEJA_LES_LOTS)
        etape = "identite"
        _marquer(cid, marque_en_cours(etape))
        # En dernier : l'identité vide efface aussi la marque (réglages vides).
        repo.restaurer_l_identite(
            cid,
            identite_vide(repo.lire_la_societe(cid) or examen.societe, examen.nom_rendu or nom),
            societe_de_test=True,
        )
        retire_ici.append(IDENTITE)
    except AnnulationRefusee as refus_tardif:
        if not retire_ici:
            # Rien n'est parti par ce clic : la marque redevient celle d'avant.
            try:
                _marquer(cid, examen.marque or None)
            except Exception:  # noqa: BLE001
                logger.exception("Société %s : la marque n'a pas pu être rendue", cid)
            raise ReinitialisationRefusee(_suite_d_un_arret(refus_tardif.message, deja_avant)) from None
        cause = refus_tardif.message.replace(" Rien n'a été retiré.", "").strip()
        message = (
            f"{cause} La réinitialisation s'est arrêtée en route : elle a déjà retiré "
            f"{liste_en_clair(deja())}. Relancez « Réinitialiser cette société de test » pour finir "
            "le travail une fois ce point réglé."
        )
        arret(etape, message)
        raise ReinitialisationRefusee(message) from refus_tardif
    except Exception as exc:  # noqa: BLE001
        logger.exception("Réinitialisation de %s interrompue à l'étape %s", cid, etape)
        if not retire_ici and not deja_avant:
            try:
                _marquer(cid, examen.marque or None)
            except Exception:  # noqa: BLE001
                logger.exception("Société %s : la marque n'a pas pu être retirée", cid)
            raise ReinitialisationInterrompue(
                f"La réinitialisation n'a pas pu commencer (étape « {ETAPES[etape]} ») : rien n'a été "
                "retiré. Recommencez dans quelques minutes."
            ) from exc
        message = (
            f"La réinitialisation s'est arrêtée à l'étape « {ETAPES[etape]} ». Elle a déjà retiré "
            f"{liste_en_clair(deja())}. Relancez « Réinitialiser cette société de test » pour finir "
            "le travail."
        )
        arret(etape, message, str(exc)[:500])
        raise ReinitialisationInterrompue(message) from exc

    resultat = {
        "company_id": cid,
        "nom": nom,
        "nom_rendu": examen.nom_rendu or nom,
        **resume,
        "bascule": bascule,
        "fichiers_retires": int(bilan.get("fichiers") or 0),
        "cumuls_effaces": int(bilan.get("cumuls") or 0),
        "dossiers_partages": int(plan.get("dossiers_partages") or 0),
        "lots_retires": int(bilan.get("lots") or 0),
        "comptes_retires": statuts.count(repo.COMPTE_SUPPRIME),
        "comptes_gardes_ailleurs": statuts.count(repo.COMPTE_GARDE_ACCES_AILLEURS),
        "comptes_gardes_adresse_reelle": statuts.count(repo.COMPTE_GARDE_ADRESSE_REELLE),
        "acces_retires": acces_retires,
        "lignes_retirees": bilan.get("lignes") or {},
        "retire": ce_qui_part(resume, bascule=bascule),
        "garde": ce_qui_reste(resume, nom, examen.nom_rendu),
    }
    resultat["vierge"] = repo.societe_est_vierge(cid)
    resultat["message"] = phrase_du_resultat(resultat)
    logger.info("Société de test %s réinitialisée par %s : %s", cid, user_id, resultat["lignes_retirees"])
    return resultat


def phrase_du_resultat(r: Mapping[str, Any]) -> str:
    """Ce que l'écran dit une fois la société remise à vide (jamais d'état silencieux)."""
    retires = [
        _n(int(r.get(cle) or 0), s, p)
        for cle, s, p in (
            ("salaries", "salarié", "salariés"),
            ("bulletins", "bulletin", "bulletins"),
            ("dsn", "DSN de test", "DSN de test"),
            ("fichiers_retires", "fichier", "fichiers"),
            ("lots_retires", "dépôt de DSN", "dépôts de DSN"),
            ("comptes_retires", "compte de l'import", "comptes de l'import"),
        )
        if r.get(cle)
    ]
    renommee = r.get("nom_rendu") and r.get("nom_rendu") != r.get("nom")
    morceaux = [
        (f"« {r.get('nom')} » redevient « {r.get('nom_rendu')} », remise à vide" if renommee
         else f"« {r.get('nom')} » est remise à vide")
        + (f" : {liste_en_clair(retires)} retirés" if retires else "")
        + ", avec toutes ses données et son identité (SIRET, adresse, convention, réglages)."
    ]
    if r.get("acces_retires"):
        morceaux.append(
            f"L'accès à la société de {r['acces_retires']} salarié(s) à leur vraie adresse est retiré "
            "(leur compte reste)."
        )
    if r.get("acces_gardes"):
        morceaux.append(
            f"Les accès des RH, administrateurs et expert-comptable ({r['acces_gardes']}) sont gardés."
        )
    if r.get("comptes_gardes_ailleurs"):
        morceaux.append(
            f"{r['comptes_gardes_ailleurs']} compte(s) de l'import gardé(s) : ils ont un accès à une autre société."
        )
    if r.get("comptes_gardes_adresse_reelle"):
        morceaux.append(
            f"{r['comptes_gardes_adresse_reelle']} compte(s) gardé(s) : activé(s) à une vraie adresse "
            "pendant la réinitialisation."
        )
    if r.get("dossiers_partages"):
        morceaux.append(
            f"{r['dossiers_partages']} dossier(s) de cumuls laissé(s) sur le disque : un homonyme d'une autre "
            "société les partage."
        )
    if r.get("vierge"):
        morceaux.append("Un nouveau dépôt de DSN peut être fait tout de suite.")
    else:
        morceaux.append(
            "Attention : Martine ne voit pas encore la société comme vide (un salarié ou un bulletin "
            "créé pendant la réinitialisation ?) : relancez « Réinitialiser cette société de test »."
        )
    return " ".join(morceaux)
