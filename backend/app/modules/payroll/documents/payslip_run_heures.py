# Orchestration génération bulletin heures (ex-generateur_fiche_paie.py). Source de vérité : app uniquement.
from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List

import calendar
import re
from jinja2 import Environment, FileSystemLoader

from app.modules.payroll.documents.arrets_reportes_bulletin import (
    appliquer_les_arrets_reportes,
    jours_reportes_maintenus,
    poser_la_trace,
)
from app.modules.payroll.engine.heures_reduction_generale import heures_remunerees_pour_la_reduction
from app.modules.payroll.engine.bulletin import creer_bulletin_final, creer_bulletin_sortie
from app.modules.payroll.engine.calcul_brut import (
    calculer_salaire_brut,
    evenements_de_la_periode,
)
from app.modules.payroll.engine.calcul_cotisations import (
    calculer_cotisations,
    jours_maintenus_du_mois,
    ratio_plafond_periode,
)
from app.modules.payroll.engine.calcul_net import calculer_net_et_impot
from app.modules.payroll.engine.conge_parental import poser_la_mutuelle_du_conge_parental
from app.modules.modulation.domain.heures_complementaires import CLE_COMPLEMENTAIRES_DU_COMPTEUR
from app.shared.domain.suspension_non_indemnisee import CLE_SUSPENSIONS_DU_SALARIE
from app.modules.payroll.engine.corrections_manuelles import (
    JournalDesCorrections,
    CLE_HEURES_COMPLEMENTAIRES_DECLAREES,
    CLE_REGULARISATIONS_HEURES,
    ajouter_regularisations,
    corriger_les_lignes_de_cotisation,
    corriger_les_lignes_de_gain,
    poser_les_corrections_en_attente,
    synchroniser_le_maintien,
)
from app.modules.payroll.engine.calcul_reduction_generale import (
    calculer_reduction_generale,
    heures_retablies_par_les_rappels_de_maintien,
    ij_complementaires_de_prevoyance,
    signaler_ecart_d_ouverture_au_premier_mois,
    signaler_ij_prevoyance_en_prime_libre,
    signaler_rappels_de_maintien_en_prime_libre,
)
from app.modules.payroll.engine.salaire_contractuel import salaire_du_mois_complet
from app.modules.payroll.engine import legal_constants as lc

# Jours qui empêchent la retenue « absence intégrale du mois ».
# `ecole` : journée payée hors entreprise (alternant). Sans elle, un mois
# sans jour « travail » effacerait aussi ces journées. Un jour de mi-temps
# thérapeutique où du temps est fait ou payé compte aussi (marque
# `temps_mi_temps_paye`, posée par le générateur sur le planning du mois).
TYPES_JOURS_COUVERTS = frozenset({"travail", "conges_payes", "ecole", "activite_partielle"})


def jour_couvert(jour: Dict[str, Any]) -> bool:
    """Un jour du planning qui empêche la retenue « absence intégrale du mois »."""
    from app.modules.payroll.engine.mi_temps_therapeutique import CLE_TEMPS_PAYE

    return jour.get("type") in TYPES_JOURS_COUVERTS or bool(jour.get(CLE_TEMPS_PAYE))
from app.modules.payroll.engine.exoneration_jei import (
    calculer_exoneration_jei,
    jei_applicable,
)
from app.modules.jei_settings.infrastructure.exonerations_repository import (
    jei_exonerations_repository,
)
from app.modules.payroll.engine.baremes_loader import (
    commune_entreprise_depuis_donnees,
    comparer_taux_vm_entreprise,
    baremes_de_l_annee,
    controler_annee_des_baremes,
    controler_baremes_sans_annee,
    controler_jour_solidarite,
)
from app.modules.payroll.engine.calcul_frais import appliquer_exoneration_note_frais
from app.modules.payroll.engine.contexte import ContextePaie
from app.shared.domain.periode_variables import bornes_mois_civil
from app.modules.payroll.engine.ijss_bulletin import (
    build_rappel_ijss_net_prime,
    compute_ijss_csg_lines,
)

from app.modules.payroll.infrastructure.arrets_connus import arrets_connus_du_salarie
from app.modules.payroll.infrastructure.salaires_de_reference import (
    poser_salaires_de_reference,
)
from .payslip_run_common import (
    creer_calendrier_etendu,
    definir_periode_de_paie,
    ecarter_iccp_du_dossier_pour_fin_cdd,
    mettre_a_jour_cumuls,
    prefetch_jours_maintien_prime,
    resolve_exit_state_for_payslip,
)
from app.modules.activite_partielle.domain.calcul import CLE_CALCUL_INDEMNITE
from app.modules.payroll.engine.activite_partielle import (
    indemnite_avec_la_prime,
    indemnite_au_net_horaire,
    net_horaire_habituel,
    alerte_smic_de_l_activite_partielle,
    est_l_indemnite,
    lignes_csg_de_l_indemnite,
    heures_chomees_de_la_retenue,
    heures_et_taux,
    ligne_d_indemnite,
)
from app.modules.payroll.engine.lien_saisie import lier_a_la_saisie
from app.modules.payroll.engine.frais_professionnels import (
    frais_et_reintegration,
    panier_non_soumis_plafonne,
)
from app.modules.payroll.engine.ppv import classer_ppv, est_une_ppv
from app.modules.payroll.documents.ppv_donnees import CLE_SAISIES as CLE_SAISIES_PPV


def etat_cet_du_bulletin(
    contexte: ContextePaie,
    reglages_cet: dict[str, Any],
    employee_id: str,
    annee: int,
    mois: int,
    heures_par_jour: float,
) -> dict[str, float] | None:
    """Le compteur CET du pied du bulletin : `None` si la société n'a pas de CET ou
    si le salarié n'y a aucun mouvement. Une lecture ratée se dit, sans arrêter le
    bulletin : le compteur n'a pas pu être imprimé."""
    if not reglages_cet.get("cet_enabled"):
        return None
    try:
        from app.modules.cet.domain.rules import etat_du_compte_au_mois
        from app.modules.cet.infrastructure import repository as cet_repo

        return etat_du_compte_au_mois(
            cet_repo.list_movements_for_employee(employee_id),
            annee,
            mois,
            hours_per_rest_day=heures_par_jour,
        )
    except Exception:  # noqa: BLE001 — le compteur manquant se dit à la RH
        logger.warning("Compteur CET illisible", exc_info=True)
        if isinstance(contexte.alertes_baremes, list):
            contexte.alertes_baremes.append(
                {
                    "code": "compteur_cet_illisible",
                    "critique": False,
                    "severity": "warning",
                    "message": (
                        "Le compte épargne-temps n'a pas pu être relu : son compteur "
                        "manque sur ce bulletin. Recalculez le bulletin avant de le remettre."
                    ),
                }
            )
        return None


def _appliquer_maintien_arret_maladie(
    contexte: ContextePaie,
    resultats_maintien: Dict[str, Any] | None,
    details_brut: List[Dict[str, Any]],
) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]], bool]:
    """Réinjecte le maintien employeur et les IJSS subrogées sur le bulletin.

    - Maintien employeur (complément soumis cotisations) : ajouté au brut
      cotisable (ligne de gain) -> cotisations et RGDU recalculées sur ce brut.
    - IJSS subrogées : ajoutées au net imposable (revenu de remplacement) avec
      leur CSG/CRDS (taux de l'année, `engine.csg_revenus_remplacement`).

    Retourne (lignes_csg_ijss, ijss_imposables, brut_modifie).
    """
    if not resultats_maintien:
        return [], [], False

    bloc_maintien = resultats_maintien.get("maintien", {}) or {}
    maintien_verse = float(bloc_maintien.get("maintien_verse") or 0.0)
    subrogation = bool(resultats_maintien.get("subrogation_active"))
    ijss_theorique = float(
        (resultats_maintien.get("ijss", {}) or {}).get("ijss_theorique") or 0.0
    )

    brut_modifie = False
    if maintien_verse > 0:
        details_brut.append(
            {
                "libelle": "Maintien de salaire employeur",
                "quantite": None,
                "taux": None,
                "gain": round(maintien_verse, 2),
                "perte": None,
                "is_maintien_employeur": True,
            }
        )
        brut_modifie = True

    lignes_csg_ijss: List[Dict[str, Any]] = []
    ijss_imposables: List[Dict[str, Any]] = []
    # Reconstitution d'un bulletin Cegid (Mont Blanc, saisie « IJSS override »,
    # marquée `ijss_releve_du_bulletin` par la chaîne) : le maintien versé (cible − montant saisi)
    # figure déjà au brut ; l'IJSS est versée au salarié directement par la CPAM
    # (hors bulletin) et NE doit PAS être réintégrée au net imposable / net à
    # payer, sous peine de double compte. Hors de ce cas, le mode jours ouvrés
    # ne fait que valoriser les journées : avec une vraie subrogation, la CPAM
    # verse les IJSS à l'employeur, qui les reverse au bulletin (défaut du
    # 24/10 : elles restaient hors bulletin, le salarié ne touchait que le
    # complément). Même marqueur que le moteur (`_verse_avec_subrogation`).
    ijss_hors_bulletin = bool(resultats_maintien.get("ijss_releve_du_bulletin"))
    # Congé de parentalité : le maintien employeur = 100 % du salaire plein, il
    # absorbe déjà les IJSS maternité (récupérées par l'employeur via subrogation
    # mais non ré-affichées). Les réintégrer au net imposable / net à payer
    # créerait un double compte. Le brut reconstruit (= salaire plein) suffit.
    est_maternite = bool(
        (resultats_maintien.get("qualification", {}) or {}).get("est_maternite")
    )
    if subrogation and ijss_theorique > 0 and not ijss_hors_bulletin and not est_maternite:
        cfg_maladie = (contexte.baremes.get("maladie", {}) or {})
        lignes_csg_ijss, _, _ = compute_ijss_csg_lines(
            ijss_theorique, cfg_maladie, annee=getattr(contexte, "year", None)
        )
        base = round(ijss_theorique, 2)
        # IJSS = revenu de remplacement : imposable et ajouté au net à payer
        # (avance employeur), non soumis aux cotisations sociales.
        ijss_imposables.append(
            {
                "prime_id": "ijss_subrogees",
                "libelle": "IJSS subrogées",
                "montant": base,
            }
        )

    return lignes_csg_ijss, ijss_imposables, brut_modifie


def _arret_de_jours_candidats(
    candidats: list[tuple[date, Dict[str, Any]]],
    contexte: ContextePaie,
    sortie: date | None = None,
) -> Dict[str, Any]:
    """Le dict `arret` de calculer_maintien pour des jours d'un même arrêt.

    `sortie` : dernier jour du contrat. L'arrêt retenu s'y arrête ; au-delà,
    ni maintien employeur, ni IJSS subrogées (la Sécurité sociale paie le
    salarié directement)."""
    candidats = sorted(candidats, key=lambda x: x[0])
    first_ev = candidats[0][1]
    first_d, last_d = candidats[0][0], candidats[-1][0]
    temps_travail = (
        (contexte.contrat or {}).get("contrat", {}).get("temps_travail", {}) or {}
    )
    # Vrai début de l'arrêt (fait métier déclaré : peut être antérieur au mois
    # courant pour un arrêt qui se poursuit). Sert au décompte du rang de jour de
    # maintien (barème D1226-1) : un arrêt long voit son maintien s'épuiser. Sans
    # cette info, on retombe sur le 1er jour d'arrêt du mois (comportement
    # historique — arrêt réputé débuter dans le mois).
    date_debut_reel = next(
        (ev.get("date_debut_arret_reel") for _, ev in candidats
         if ev.get("date_debut_arret_reel")),
        None,
    )
    # Vraie fin calendaire de l'arrêt (week-end/férié en bord de mois) : les
    # jours non travaillés ne sont pas typés au calendrier, la borne déclarée
    # prime donc sur le dernier jour typé. Le moteur borne ses montants à
    # l'intersection arrêt×période (_intersection_dates) : seuls rang de jour,
    # franchises et décompte total deviennent calendaires.
    fins_reelles = [
        str(ev.get("date_fin_arret_reel"))[:10] for _, ev in candidats
        if ev.get("date_fin_arret_reel")
    ]
    date_fin = last_d.isoformat()
    if fins_reelles and max(fins_reelles) > date_fin:
        date_fin = max(fins_reelles)
    fin_apres_la_sortie = None
    if sortie is not None and date_fin > sortie.isoformat():
        fin_apres_la_sortie, date_fin = date_fin, sortie.isoformat()
    return {
        # Fin déclarée de l'arrêt quand elle dépasse la sortie : le bulletin le dit.
        "fin_apres_la_sortie": fin_apres_la_sortie,
        "arret_type": first_ev["arret_type"],
        "date_debut": str(date_debut_reel)[:10] if date_debut_reel else first_d.isoformat(),
        "date_fin": date_fin,
        "subrogation_active": bool(first_ev.get("subrogation_active", True)),
        "nombre_enfants": int(first_ev.get("nombre_enfants") or 0),
        "is_temps_partiel": bool(
            first_ev.get("is_temps_partiel")
            if first_ev.get("is_temps_partiel") is not None
            else temps_travail.get("is_temps_partiel", False)
        ),
        "quotite_temps_partiel": float(
            first_ev.get("quotite_temps_partiel")
            or temps_travail.get("quotite", 1.0)
            or 1.0
        ),
        # Mi-temps thérapeutique : la quotité travaillée du mois (TPT-b).
        # Arrêt à cheval sur deux mois : celle du mois du bulletin (ses derniers jours).
        "quotite_mi_temps": next(
            (ev.get("quotite_mi_temps") for _, ev in reversed(candidats) if ev.get("quotite_mi_temps")),
            None,
        ),
        "historique_arrets_annee": first_ev.get("historique_arrets_annee") or [],
        "date_dernier_arret": first_ev.get("date_dernier_arret"),
        "salaire_periode_reelle": float(first_ev.get("salaire_periode_reelle") or 0.0),
        "maintien_base_ouvree": bool(first_ev.get("maintien_base_ouvree")),
        # Date de l'accident, quand elle est saisie : elle choisit le plafond
        # des IJ d'accident du travail (décret n° 2026-909).
        "date_accident": next(
            (ev.get("date_accident") for _, ev in candidats if ev.get("date_accident")), None
        ),
    }


def _regrouper_par_arret(
    candidats: list[tuple[date, Dict[str, Any]]],
) -> list[list[tuple[date, Dict[str, Any]]]]:
    """Les jours d'arrêt du mois, arrêt par arrêt.

    Chaque demande validée pose ses bornes (`date_debut_arret_reel`, `…fin…`)
    sur ses jours : deux bornes différentes, deux arrêts. Des demandes qui se
    recouvrent sont un même arrêt. Un jour sans bornes (calendrier ancien) :
    tous les jours du mois restent un seul arrêt, comme avant.
    """
    if any(not ev.get("date_debut_arret_reel") for _, ev in candidats):
        return [candidats]
    groupes: dict[tuple[str, str], list[tuple[date, Dict[str, Any]]]] = {}
    for d, ev in candidats:
        debut = str(ev.get("date_debut_arret_reel"))[:10]
        fin = str(ev.get("date_fin_arret_reel") or debut)[:10]
        groupes.setdefault((debut, max(fin, d.isoformat())), []).append((d, ev))
    arrets: list[tuple[str, str, list[tuple[date, Dict[str, Any]]]]] = []
    for (debut, fin), jours in sorted(groupes.items()):
        if arrets and debut <= arrets[-1][1]:
            d0, f0, j0 = arrets[-1]
            arrets[-1] = (d0, max(f0, fin), j0 + jours)
        else:
            arrets.append((debut, fin, jours))
    return [jours for _, _, jours in arrets]


def _extraire_arret_pour_maintien(
    calendrier_etendu: List[Dict[str, Any]],
    contexte: ContextePaie,
    date_debut_periode: date,
    date_fin_periode: date,
) -> Dict[str, Any] | None:
    """Construit le dict `arret` attendu par calculer_maintien si un arrêt typé est présent.

    Plusieurs arrêts dans le mois : le dict du premier, et `arrets_du_mois`, un
    dict par arrêt, que calculer_maintien calcule chacun seul ([F11-bis]).

    Mois de sortie : seuls les jours jusqu'au dernier jour du contrat comptent
    (heures et forfait jours passent ici).
    """
    from app.modules.payroll.application.planning_apres_sortie import date_de_sortie

    sortie = date_de_sortie(((contexte.contrat or {}).get("contrat") or {}).get("date_sortie"))
    if sortie is not None and sortie < date_fin_periode:
        date_fin_periode = sortie
    candidats: list[tuple[date, Dict[str, Any]]] = []
    for ev in calendrier_etendu:
        dc = ev.get("date_complete")
        if not dc:
            continue
        d = date.fromisoformat(str(dc)[:10])
        if not (date_debut_periode <= d <= date_fin_periode):
            continue
        porte_arret = ev.get("type") == "arret_maladie" or ev.get(
            "date_debut_arret_reel"
        ) or ev.get("date_fin_arret_reel")
        if not porte_arret or not ev.get("arret_type"):
            continue
        candidats.append((d, ev))
    if not candidats:
        return None
    arrets = [
        _arret_de_jours_candidats(jours, contexte, sortie) for jours in _regrouper_par_arret(candidats)
    ]
    if len(arrets) == 1:
        return arrets[0]
    return {**arrets[0], "arrets_du_mois": arrets}


def debut_sous_contrat(contexte: ContextePaie, debut: date) -> date:
    """Le début du maintien et des IJ subrogées du bulletin : jamais avant
    l'entrée du contrat (relecture A9, 18/11). Un nouveau contrat le mois
    d'après un départ repayait les jours que l'ancien contrat a déjà payés."""
    from app.modules.payroll.application.planning_apres_sortie import date_de_sortie

    entree = date_de_sortie(((contexte.contrat or {}).get("contrat") or {}).get("date_entree"))
    return max(debut, entree) if entree is not None else debut


def noter_l_arret_apres_la_sortie(
    arret: Dict[str, Any] | None, resultats_maintien: Dict[str, Any] | None
) -> None:
    """Arrêt qui continue après le dernier jour du contrat : une phrase sur le
    bulletin, plutôt qu'un maintien et des IJ qui s'arrêtent sans le dire (A1)."""
    if not arret or resultats_maintien is None:
        return
    fins = [arret.get("fin_apres_la_sortie")] + [
        a.get("fin_apres_la_sortie") for a in arret.get("arrets_du_mois") or []
    ]
    fin = max((str(f)[:10] for f in fins if f), default=None)
    if not fin:
        return
    phrase = (
        f"Arrêt déclaré jusqu'au {date.fromisoformat(fin):%d/%m/%Y}, après le dernier "
        "jour du contrat : le maintien et les IJ subrogées s'arrêtent à la sortie, "
        "la Sécurité sociale paie ensuite le salarié directement."
    )
    alertes = list(resultats_maintien.get("alertes") or [])
    if phrase not in alertes:
        resultats_maintien["alertes"] = alertes + [phrase]


def poser_les_arrets_connus(
    arret: Dict[str, Any] | None,
    company_id: str | None,
    employee_id: str | None,
    year: int,
    month: int,
) -> None:
    """Les arrêts du salarié lus aux calendriers, pour chaîner une prolongation.

    Le pliant « Maintien & subrogation » lit les mêmes : bulletin et aperçu
    disent la même chose d'une prolongation.
    """
    if not arret or not company_id or not employee_id:
        return
    try:
        arret["arrets_connus"] = arrets_connus_du_salarie(str(employee_id), year, month)
    except Exception:
        logging.warning(
            "Arrêts du salarié %s non lus : une prolongation se calcule comme un nouvel arrêt",
            employee_id,
            exc_info=True,
        )
        from app.modules.payroll.engine.replis import CODE_REPLI_ARRETS_ILLISIBLES, noter_repli

        noter_repli(CODE_REPLI_ARRETS_ILLISIBLES)


def arrets_de_l_annee(employee_id: str, year: int, month: int) -> list[dict[str, str]]:
    """Les arrêts de l'année d'avant et de l'année jusqu'au mois du bulletin,
    lus dans les calendriers.

    Sert au crédit de carence payée : ceux de janvier à juillet de Colorplast
    viennent des calendriers repris, pas de l'écran des absences. Chaque jour
    d'arrêt porte ses dates réelles (`date_debut_arret_reel`, `…fin…`).

    L'année d'avant aussi : le crédit se compte par année civile de début de
    l'arrêt (convention de la plasturgie : « premier arrêt de travail au cours
    d'une année civile ») ; un arrêt de décembre payé en janvier (période du
    forfait), ou prolongé en janvier, doit être reconnu comme tel.
    """
    from app.core.database import supabase

    def _lire(annee: int, jusqu_au_mois: int) -> list:
        return (
            supabase.table("employee_schedules")
            .select("month, planned_calendar")
            .eq("employee_id", employee_id)
            .eq("year", annee)
            .lte("month", jusqu_au_mois)
            .execute()
            .data
        ) or []

    lignes = _lire(year - 1, 12) + _lire(year, month)
    arrets: dict[tuple[str, str], str] = {}
    for ligne in lignes:
        calendrier = (ligne.get("planned_calendar") or {}).get("calendrier_prevu") or []
        for jour in calendrier if isinstance(calendrier, list) else []:
            debut = (jour or {}).get("date_debut_arret_reel")
            if not debut:
                continue
            fin = jour.get("date_fin_arret_reel") or debut
            arrets.setdefault((str(debut)[:10], str(fin)[:10]), str(jour.get("arret_type") or "maladie"))
    return [
        {"debut": debut, "fin": fin, "type": type_arret}
        for (debut, fin), type_arret in sorted(arrets.items())
    ]


def jour_du_calendrier_final(
    jour_prevu: Dict[str, Any],
    jour_reel: Dict[str, Any] | None,
    day_num: int,
) -> Dict[str, Any]:
    """Le jour retenu pour la paie, entre ce qui était prévu et ce qui a été pointé.

    Le pointage prime quand il existe. **Sans pointage, on retient le prévu** —
    un jour sans donnée n'est pas un jour d'absence.

    Le moteur en faisait auparavant une « absence injustifiée », donc une
    retenue. C'est l'inverse de la bonne règle : une absence est un fait
    constaté — zéro heure saisie, ou une demande validée posée sur le planning
    — pas un trou dans les données. Le repli existant ne couvrait que les mois
    *entièrement* sans pointage ; les calendriers réels sont partiels (322 h
    pointées pour 1 113 prévues chez Colorplast en janvier), et chaque jour
    manquant était retenu à tort.
    """
    if jour_reel:
        jour_final = jour_reel.copy()
    else:
        jour_final = jour_prevu.copy()
    jour_final["jour"] = day_num
    return jour_final


def jours_prevus_autour_du_mois(
    chemin_employe: Path, annee: int, mois: int
) -> List[Dict[str, Any]]:
    """Planning du mois et de ses deux voisins, chaque jour daté (`annee`, `mois`).

    Sert au mois d'entrée ou de sortie : l'horaire d'une entrée le 28 se lit
    sur le mois suivant (cf. `engine.heures_prevues`). Un mois absent ou
    illisible est simplement sauté.
    """
    jours: List[Dict[str, Any]] = []
    for decalage in (-1, 0, 1):
        m, a = mois + decalage, annee
        if m == 0:
            m, a = 12, annee - 1
        elif m == 13:
            m, a = 1, annee + 1
        chemin = chemin_employe / "calendriers" / f"{m:02d}.json"
        if not chemin.exists():
            continue
        try:
            prevu = json.loads(chemin.read_text(encoding="utf-8")).get(
                "calendrier_prevu", []
            )
        except (json.JSONDecodeError, OSError, AttributeError):
            continue
        for jour in prevu or []:
            if isinstance(jour, dict) and jour.get("jour") is not None:
                jours.append({**jour, "annee": a, "mois": m})
    return jours


def _preparer_calendrier_enrichi(
    chemin_employe: Path, annee: int, mois: int
) -> List[Dict[str, Any]]:
    """Compare prévisionnel et réel pour le mois ; retourne le calendrier enrichi (heures)."""
    chemin_calendrier_prevu = chemin_employe / "calendriers" / f"{mois:02d}.json"
    chemin_horaires_reels = chemin_employe / "horaires" / f"{mois:02d}.json"
    if not chemin_calendrier_prevu.exists():
        raise FileNotFoundError(
            f"Calendrier prévisionnel introuvable : {chemin_calendrier_prevu}"
        )
    calendrier_prevu_data = json.loads(
        chemin_calendrier_prevu.read_text(encoding="utf-8")
    ).get("calendrier_prevu", [])
    horaires_reels_data = (
        json.loads(chemin_horaires_reels.read_text(encoding="utf-8"))
        if chemin_horaires_reels.exists()
        else {}
    )
    prevu_par_jour = {j["jour"]: j for j in calendrier_prevu_data}
    reels_par_jour = {j["jour"]: j for j in horaires_reels_data.get("calendrier", [])}
    calendrier_final_mois = []
    _, num_days = calendar.monthrange(annee, mois)
    for day_num in range(1, num_days + 1):
        jour_final = jour_du_calendrier_final(
            prevu_par_jour.get(day_num, {}), reels_par_jour.get(day_num), day_num
        )
        calendrier_final_mois.append(jour_final)
    return calendrier_final_mois

logger = logging.getLogger(__name__)


def _libelle_periode(periode: object) -> str | None:
    """« 01/06/2026 – 31/05/2027 » → « 2026-2027 »."""
    annees = re.findall(r"(\d{4})", str(periode or ""))
    if len(annees) >= 2:
        return f"{annees[0]}-{annees[1]}"
    return annees[0] if annees else None


def periodes_depuis_compteurs(
    compteurs: dict | None,
    *,
    brut_periode_precedente: float | None,
    brut_en_cours_avant_mois: float | None,
) -> dict | None:
    """Met en forme, pour calcul_brut, les compteurs du pied de page et la
    rémunération des périodes de référence.

    Les droits d'une période sont « pris + solde » : le champ `acquis` ne suit
    pas une reprise de compteurs (salarié 086 : 7,0 pour un solde de 2,78)."""
    if not isinstance(compteurs, dict) or not compteurs:
        return None
    sortie: dict = {}
    precedente = compteurs.get("conges_payes_periode_precedente")
    if isinstance(precedente, dict):
        pris = float(precedente.get("pris") or 0.0)
        solde = float(precedente.get("solde") or 0.0)
        sortie["periode_precedente"] = {
            "libelle": _libelle_periode(precedente.get("periode")) or "période précédente",
            "brut": None if brut_periode_precedente is None else round(float(brut_periode_precedente), 2),
            "droits": round(pris + solde, 2),
            "restants": round(solde, 2),
        }
    en_cours = compteurs.get("conges_payes")
    if isinstance(en_cours, dict):
        pris = float(en_cours.get("pris") or 0.0)
        solde = float(en_cours.get("solde") or 0.0)
        sortie["periode_en_cours"] = {
            "libelle": _libelle_periode(en_cours.get("periode")) or "période en cours",
            "brut_avant_mois": None if brut_en_cours_avant_mois is None else round(float(brut_en_cours_avant_mois), 2),
            "droits": round(pris + solde, 2),
            "restants": round(solde, 2),
        }
    return sortie or None


def _brut_de_la_periode_precedente(employee_id: str, cumuls: dict | None, *, entree: date | None = None) -> float | None:
    """La rémunération brute de la période de référence précédente : le
    `brut_reference_n_1` des cumuls du dernier mois de cette période ; à défaut
    la somme des bruts des bulletins de la période ; sinon inconnue.

    Quand l'ancien logiciel a payé le dernier mois de la période (bulletin
    importé), ses bulletins font foi : le cumul de ce mois est celui d'un rejeu
    de Martine, que la reprise ne réécrit pas (CDD de Comitech : 2 072,64 € au
    cumul de mai contre 1 966,83 € au bulletin de Quadra)."""
    from app.core.database import supabase

    nested = (cumuls or {}).get("cumuls", cumuls) if isinstance(cumuls, dict) else {}
    debut_txt = (nested or {}).get("brut_reference_period_start")
    try:
        debut = date.fromisoformat(str(debut_txt))
    except (TypeError, ValueError):
        return None
    fin_precedente = debut - timedelta(days=1)
    debut_precedente = date(debut.year - 1, debut.month, debut.day)
    try:
        from app.modules.payroll.infrastructure.reference_dixieme import base_de_reference
        resultat = base_de_reference(supabase, employee_id, debut_precedente, fin_precedente, entree=entree)
        if resultat.alertes:
            from app.modules.payroll.engine.replis import CODE_REPLI_REFERENCE_CONGES, noter_repli
            noter_repli(CODE_REPLI_REFERENCE_CONGES)
        return resultat.base
    except Exception as exc:
        logger.warning("Rémunération de la période de congés précédente indisponible : %s", exc)
        from app.modules.payroll.engine.replis import CODE_REPLI_CONGES_FIN_CONTRAT, noter_repli
        noter_repli(CODE_REPLI_CONGES_FIN_CONTRAT)
        return None


def _debut_de_la_periode_en_cours(compteurs: dict | None) -> date | None:
    """« 01/06/2026 – 31/05/2027 » → 01/06/2026 : la période des compteurs."""
    en_cours = (compteurs or {}).get("conges_payes") if isinstance(compteurs, dict) else None
    trouve = re.search(r"(\d{2})/(\d{2})/(\d{4})", str((en_cours or {}).get("periode") or ""))
    if not trouve:
        return None
    jour, mois, annee = (int(x) for x in trouve.groups())
    return date(annee, mois, jour)


def remuneration_des_periodes(
    employee_id: str, cumuls: dict | None, compteurs: dict | None
) -> tuple[float | None, float | None]:
    """(brut de la période précédente, brut de la période en cours avant le
    mois de sortie), alignés sur la période des compteurs.

    Les cumuls lus sont ceux du mois précédent. Au premier mois d'une période
    (départ en juin), ils appartiennent à la période close : la période en
    cours part de 0 et la période précédente prend ce cumul (L3141-24 I). Le
    brut de la période en cours vaut None quand les cumuls ne portent aucune
    période (mois repris de l'ancien logiciel sans cumul)."""
    photographie = (cumuls or {}).get("reference_dixieme_conges") if isinstance(cumuls, dict) else None
    if isinstance(photographie, dict):
        return (
            (photographie.get("periode_precedente") or {}).get("base"),
            (photographie.get("periode_en_cours") or {}).get("base_avant_mois"),
        )
    from app.modules.payroll.engine.reference_remuneration import lire_brut_reference_depuis_cumuls

    nested = (cumuls or {}).get("cumuls", cumuls) if isinstance(cumuls, dict) else {}
    try:
        debut_des_cumuls = date.fromisoformat(str((nested or {}).get("brut_reference_period_start")))
    except (TypeError, ValueError):
        debut_des_cumuls = None
    debut_en_cours = _debut_de_la_periode_en_cours(compteurs)
    if debut_des_cumuls is not None and debut_en_cours is not None and debut_des_cumuls < debut_en_cours:
        precedente = _brut_de_la_periode_precedente(
            employee_id, {"cumuls": {"brut_reference_period_start": debut_en_cours.isoformat()}}
        )
        return precedente, 0.0
    if debut_des_cumuls is None:
        # Mois repris sans cumul : la période précédente se lit quand même à sa
        # fin (cumul ou bulletins), pour comparer dixième et maintien.
        precedente = (
            _brut_de_la_periode_precedente(
                employee_id, {"cumuls": {"brut_reference_period_start": debut_en_cours.isoformat()}}
            )
            if debut_en_cours is not None
            else None
        )
        return precedente, None
    return _brut_de_la_periode_precedente(employee_id, cumuls), lire_brut_reference_depuis_cumuls(cumuls)


def cp_fin_de_contrat(
    contexte, employee_id: str | None, year: int, month: int, *, depart_du_mois: bool = False
) -> dict | None:
    """Au dernier mois d'un CDD ou d'une mission, ou au mois d'un autre départ
    (démission, licenciement, rupture…) : les compteurs de congés du pied de
    page et la rémunération des périodes, pour l'indemnité compensatrice de
    congés (calcul_brut). Sinon None, et aucune requête."""
    if not employee_id:
        return None
    premier = date(year, month, 1)
    dernier = date(year, month, calendar.monthrange(year, month)[1])
    fin_cdd = bool(contexte.is_cdd) and contexte.est_dernier_mois_cdd(premier, dernier)
    fin_mission = bool(getattr(contexte, "is_interim", False)) and contexte.est_dernier_mois_mission(premier, dernier)
    if not (fin_cdd or fin_mission or depart_du_mois):
        return None
    try:
        from app.modules.absences.application.queries import get_absence_balances_for_payslip

        compteurs = get_absence_balances_for_payslip(employee_id, year, month)
    except Exception as exc:  # noqa: BLE001 — repli : dixième global, dit dans le détail
        logger.warning("Compteurs de congés indisponibles pour l'indemnité de fin de contrat : %s", exc)
        from app.modules.payroll.engine.replis import CODE_REPLI_CONGES_FIN_CONTRAT, signaler_repli

        signaler_repli(contexte, CODE_REPLI_CONGES_FIN_CONTRAT)
        return None
    precedente, avant_le_mois = remuneration_des_periodes(employee_id, contexte.cumuls, compteurs)
    return periodes_depuis_compteurs(
        compteurs,
        brut_periode_precedente=precedente,
        brut_en_cours_avant_mois=avant_le_mois,
    )


def poser_le_depart_du_mois(
    contexte, employee_id: str, year: int, month: int, date_debut_periode: date, date_fin_periode: date
) -> None:
    """Départ rattaché à ce bulletin : indemnités du dossier, et compteurs de
    congés pour l'indemnité compensatrice (règle légale par période).

    Les bornes passées sont celles du MOIS CIVIL du bulletin, aux heures comme
    au forfait jours (payslip_run_forfait.poser_le_depart_du_forfait) : un
    départ appartient au bulletin du mois civil de son dernier jour, comme
    l'écran, le reçu et le contrôle des documents le cherchent ([H12])."""
    contexte.exit_indemnities, contexte.block_iccp_cdd = resolve_exit_state_for_payslip(
        employee_id,
        year,
        month,
        date_debut_periode=date_debut_periode,
        date_fin_periode=date_fin_periode,
        alertes=contexte.alertes_baremes if hasattr(contexte, "alertes_baremes") else None,
    )
    depart = contexte.exit_indemnities is not None or bool(contexte.block_iccp_cdd)
    ecarter_iccp_du_dossier_pour_fin_cdd(contexte, date_debut_periode, date_fin_periode)
    contexte.depart_du_mois = depart
    contexte.cp_fin_de_contrat = cp_fin_de_contrat(
        contexte, employee_id, year, month, depart_du_mois=depart
    )


def heures_sup_saisies(saisie_du_mois: dict) -> tuple[float, float] | None:
    """Les heures sup saisies à la main (25 %, 50 %), None sans saisie : elles
    font foi sur le planning (`calcul_brut`), donc aussi pour le compteur de
    récupération, sans quoi elles seraient payées et mises au compteur."""
    h25 = float(saisie_du_mois.get("heures_supplementaires_conjoncturelles") or 0)
    h50 = float(saisie_du_mois.get("heures_supplementaires_conjoncturelles_50") or 0)
    if saisie_du_mois.get("heures_sup_declarees_au_bulletin") or h25 > 0 or h50 > 0:
        return h25, h50
    return None


def run_payslip_generation_heures(
    employee_path: Path,
    year: int,
    month: int,
    engine_root: Path,
    company_id: str | None = None,
    employee_id: str | None = None,
    baremes_override: dict | None = None,
    persister: bool = True,
    contract_period_id: str | None = None,
) -> dict:
    """
    Génère un bulletin heures en processus (sans subprocess).
    `contract_period_id` : bulletin du contrat rangé d'un mois partagé [D3] : le
    compteur de récupération est celui du contrat de la fiche, on n'y touche pas.
    `persister=False` (bac à sable) : même calcul, mais aucun mouvement de
    modulation ou de CET n'est créé ni finalisé, aucun compteur synchronisé,
    et le bulletin n'est pas imprimé en PDF.
    Lit les JSON préparés sous employee_path et engine_root, appelle le moteur app.modules.payroll.engine,
    écrit cumuls et PDF, retourne le bulletin_final (dict).
    """
    employee_folder_name = employee_path.name
    chemin_saisie = employee_path / "saisies" / f"{month:02d}.json"
    if not chemin_saisie.exists():
        raise FileNotFoundError(f"Fichier de saisie introuvable : {chemin_saisie}")

    saisie_du_mois = json.loads(chemin_saisie.read_text(encoding="utf-8"))
    montant_acompte = saisie_du_mois.get("acompte", 0.0)
    shift_payroll_summary = saisie_du_mois.get("shift_payroll_summary") or {}

    prev_month = month - 1 if month > 1 else 12
    year if month > 1 else year - 1
    chemin_cumuls = employee_path / "cumuls" / f"{prev_month:02d}.json"

    # entreprise.json isolé par génération (évite la concurrence multi-tenant sur
    # le fichier partagé data/entreprise.json) ; repli sur le partagé si absent.
    chemin_entreprise_isole = employee_path / "entreprise.json"
    chemin_entreprise = (
        chemin_entreprise_isole
        if chemin_entreprise_isole.exists()
        else engine_root / "data" / "entreprise.json"
    )
    contexte = ContextePaie(
        chemin_contrat=str(employee_path / "contrat.json"),
        chemin_entreprise=str(chemin_entreprise),
        chemin_cumuls=str(chemin_cumuls),
        chemin_data_dir=str(engine_root / "data"),
        baremes_override=baremes_override,
    )
    # Aiguillage Fillon (< 2026) / RGDU (>= 2026) et suppression des bandeaux maladie/AF.
    contexte.year = year
    contexte.month = month
    # Corrections faites à la main depuis le bulletin (théorème, étape 2) : le
    # moteur les pose ligne par ligne, là où chaque ligne naît.
    contexte.corrections_du_mois = JournalDesCorrections.depuis(saisie_du_mois)
    # Barèmes de l'année du bulletin (année figée, plafond de la Sécurité sociale) ;
    # ceux qui restent d'une autre année : alerte sur le bulletin.
    contexte.baremes = baremes_de_l_annee(contexte.baremes, year)
    contexte.reprendre_avantages_en_nature_figes(year)
    contexte.alertes_baremes.extend(controler_annee_des_baremes(contexte.baremes, year))
    contexte.alertes_baremes.extend(controler_baremes_sans_annee(contexte.baremes, year))
    contexte.alertes_baremes.extend(
        controler_jour_solidarite(contexte.entreprise.get("parametres_paie"), year)
    )
    # Deux fenêtres : le bulletin porte le mois civil, les heures sup et les
    # paniers suivent la fenêtre arrêtée par la gestionnaire de paie.
    fenetre_cfg = (
        contexte.entreprise.get("parametres_paie", {}).get("periode_variables") or {}
    )
    if fenetre_cfg.get("debut") and fenetre_cfg.get("fin"):
        date_debut_variables = date.fromisoformat(str(fenetre_cfg["debut"])[:10])
        date_fin_variables = date.fromisoformat(str(fenetre_cfg["fin"])[:10])
    else:
        # Repli : aucune fenêtre transmise (appel direct du moteur, tests) —
        # la règle société, comme avant.
        date_debut_variables, date_fin_variables = definir_periode_de_paie(
            contexte, year, month
        )

    date_debut_periode, date_fin_periode = bornes_mois_civil(year, month)
    contexte.date_debut_periode = date_debut_periode
    contexte.date_fin_periode = date_fin_periode
    contexte.date_debut_variables = date_debut_variables
    contexte.date_fin_variables = date_fin_variables
    precedent = saisie_du_mois.get("bulletin_precedent")
    contexte.bulletin_precedent = precedent if isinstance(precedent, dict) else None
    contexte.date_fin_variables_societe = fenetre_cfg.get("fin_societe")
    # Résumé de la compensation entre semaines (option société), pour la
    # mention du bulletin et payslip_data.
    contexte.compensation_semaines = saisie_du_mois.get("compensation_semaines") or None
    # Premier mois après une reprise : les absences datées jusqu'à la bascule ont
    # été traitées par l'ancien logiciel (cf. fin_de_la_reprise_au_premier_mois).
    from app.shared.reprise_paie import fin_de_la_reprise_au_premier_mois

    contexte.fin_de_la_reprise = fin_de_la_reprise_au_premier_mois(company_id, year, month)
    if employee_id:
        poser_le_depart_du_mois(
            contexte, employee_id, year, month, date_debut_periode, date_fin_periode
        )
    else:
        contexte.cp_fin_de_contrat = None
    logging.info(
        "Bulletin : %s - %s | variables : %s - %s",
        date_debut_periode.strftime("%d/%m/%Y"),
        date_fin_periode.strftime("%d/%m/%Y"),
        date_debut_variables.strftime("%d/%m/%Y"),
        date_fin_variables.strftime("%d/%m/%Y"),
    )

    # L'union des deux fenêtres : le filtrage par type se fait plus bas, dans
    # calcul_brut.evenements_de_la_periode.
    calendrier_etendu = creer_calendrier_etendu(
        employee_path,
        min(date_debut_periode, date_debut_variables),
        max(date_fin_periode, date_fin_variables),
    )
    modulation_movement_ids: list[str] = []
    modulation_result = None
    if employee_id and company_id and not contract_period_id:
        from app.modules.modulation.application.payroll_hook import (
            apply_modulation_hour_account_to_calendar,
        )

        from app.modules.modulation.domain.compteur_reporte import CLE_BILAN_DES_SEMAINES
        from app.modules.payroll.engine.calcul_brut import _taux_majoration_hs
        from app.modules.payroll.engine.corrections_manuelles import (
            heures_complementaires_declarees,
        )

        # Heures de récupération : la fenêtre où la paie compte les heures sup,
        # et les taux qu'elle leur aurait appliqués (équivalent majoré).
        majorations_hs = {
            cle: taux
            for cle, taux in (
                ("travail_hs25", _taux_majoration_hs(contexte, 0)),
                ("travail_hs50", _taux_majoration_hs(contexte, 1)),
            )
            if taux
        }
        calendrier_etendu, modulation_movement_ids, modulation_result = (
            apply_modulation_hour_account_to_calendar(
                str(company_id),
                employee_id,
                year,
                month,
                calendrier_etendu,
                persister=persister,
                bornes_variables=(date_debut_variables, date_fin_variables),
                majorations=majorations_hs,
                heures_declarees=heures_sup_saisies(saisie_du_mois),
                bilan_des_semaines=saisie_du_mois.get(CLE_BILAN_DES_SEMAINES),
                complementaires_declarees=heures_complementaires_declarees(saisie_du_mois),
            )
        )
        if modulation_result and modulation_result.complementaires is not None:
            # Temps partiel au compteur : heures complémentaires, pas heures sup.
            saisie_du_mois = {
                **saisie_du_mois,
                CLE_COMPLEMENTAIRES_DU_COMPTEUR: modulation_result.complementaires,
            }
        if modulation_result and modulation_result.declaration_restante is not None:
            # Ce qui reste à payer des heures saisies : le moteur le lira là.
            saisie_du_mois = {
                **saisie_du_mois,
                "heures_supplementaires_conjoncturelles": modulation_result.declaration_restante[0],
                "heures_supplementaires_conjoncturelles_50": modulation_result.declaration_restante[1],
            }
        from app.modules.modulation.application.payroll_hook import (
            etat_recuperation_du_bulletin,
        )

        # Lu par le pied du bulletin (compteur « Récup. (h) ») ; None quand la
        # société paie ses heures sup.
        contexte.recuperation_du_mois = etat_recuperation_du_bulletin(
            str(company_id),
            employee_id,
            year,
            month,
            credit_du_calcul=(modulation_result.repos_credite if modulation_result else 0.0),
        )
        heures_payees = float((contexte.recuperation_du_mois or {}).get("paye") or 0.0)
        if heures_payees > 0:
            # Solde de récupération payé ce mois-ci (choix de la RH) : une
            # prime au taux horaire de base, sans les régimes des heures sup.
            from app.modules.modulation.domain.hour_account_rules import (
                saisie_paiement_solde,
            )
            from app.modules.payroll.engine.calcul_brut import _get_salaire_horaire_base

            taux_de_base = _get_salaire_horaire_base(contexte, contexte.duree_hebdo_contrat)
            saisie_du_mois = {
                **saisie_du_mois,
                "primes": [
                    *(saisie_du_mois.get("primes") or []),
                    saisie_paiement_solde(heures_payees, taux_de_base),
                ],
            }
    cet_movement_ids: list[str] = []
    cet_withdrawal_ids: list[str] = []
    if employee_id:
        from app.modules.cet.application.payroll_hook import (
            apply_cet_deposits_to_calendar,
            apply_cet_withdrawals_to_calendar,
        )
        from app.modules.cet.infrastructure.repository import get_cet_settings_row

        calendrier_etendu, cet_movement_ids = apply_cet_deposits_to_calendar(
            employee_id, year, month, calendrier_etendu
        )
        settings_row = get_cet_settings_row(str(company_id or ""))
        hprd = float(settings_row.get("hours_per_rest_day") or 7)
        calendrier_etendu, cet_withdrawal_ids = apply_cet_withdrawals_to_calendar(
            employee_id, year, month, calendrier_etendu, hours_per_rest_day=hprd
        )
        # Compteur « CET (h) » du pied du bulletin ; None sans compte ouvert.
        contexte.cet_du_mois = etat_cet_du_bulletin(
            contexte, settings_row, employee_id, year, month, hprd
        )
    # Lu sous la clé `calendrier`, absente des lignes en base (chemin mort, cf.
    # `payslip_generator`) : seuls les compteurs de pied de bulletin le lisent
    # encore. La prime d'ancienneté ne s'en sert plus (26/11).
    chemin_horaires = employee_path / "horaires" / f"{month:02d}.json"
    saisie_horaires = (
        json.loads(chemin_horaires.read_text(encoding="utf-8"))
        if chemin_horaires.exists()
        else {}
    )
    calendrier_du_mois = saisie_horaires.get("calendrier", [])

    primes_soumises = []
    primes_non_soumises = []
    primes_soumises_impot = []
    # Part exonérée de la PPV : hors du brut soumis, dans la rémunération de la
    # réduction générale (CSS L241-13, III ; voir CLE_PPV_ANNEE).
    ppv_hors_brut = 0.0
    # Indemnités d'activité partielle (chômage partiel) : revenus de remplacement
    # exonérés de cotisations sociales, soumis CSG/CRDS au taux réduit des revenus
    # de remplacement (même 3,8 %/2,9 % que les IJSS), imposables. Traitées via le
    # même canal que les IJSS subrogées (cf. plus bas).
    indemnites_remplacement: List[Dict[str, Any]] = []
    #: Les indemnités calculées au calendrier, avec de quoi y porter la prime
    #: d'ancienneté une fois le brut calculé (R5122-18).
    calculs_des_indemnites: List[tuple] = []
    heures_activite_partielle = 0.0
    catalogue_primes = {p["id"]: p for p in contexte.baremes["primes"]}
    effectif_entreprise = contexte.effectif
    # PPV : données lues par le générateur (PPV de l'année, rémunération des
    # 12 mois d'avant, accord d'intéressement). Sans bulletin d'avant, le
    # salaire du mois tient lieu de rémunération moyenne.
    donnees_ppv = saisie_du_mois.get(CLE_SAISIES_PPV)
    if isinstance(donnees_ppv, dict) and donnees_ppv.get("remuneration_mensuelle_moyenne") is None:
        donnees_ppv["remuneration_mensuelle_moyenne"] = contexte.salaire_base_mensuel
    # Le Smic des 3 Smic : durée légale, sans heures sup, au prorata d'un temps partiel.
    heures_mensuelles_ppv = min((contexte.duree_hebdo_contrat * 52) / 12, (lc.DUREE_LEGALE_HEBDO * 52) / 12)
    lignes_cotisations_ppv: List[Dict[str, Any]] = []

    for cle in ["primes", "notes_de_frais", "autres"]:
        for saisie in saisie_du_mois.get(cle, []):
            # Remboursement de frais professionnels (note de frais du module,
            # indemnité forfaitaire) : versé au net, hors montant net social.
            ligne_frais, reint_frais = frais_et_reintegration(
                saisie, contexte.baremes.get("frais_pro")
            )
            if ligne_frais is not None:
                if reint_frais:
                    primes_soumises.append(reint_frais)
                primes_non_soumises.append(ligne_frais)
                continue
            prime_id = (
                saisie.get("prime_id")
                or saisie.get("libelle", "").replace(" ", "_").lower()
            )
            montant = float(saisie.get("montant", 0.0))
            libelle = (
                saisie.get("libelle")
                or saisie.get("name")
                or prime_id.replace("_", " ")
            )

            rappel_ijss_net = build_rappel_ijss_net_prime(
                prime_id=str(prime_id),
                libelle=str(libelle),
                montant=montant,
                baremes_maladie=contexte.baremes.get("maladie"),
                annee=year,
            )
            if rappel_ijss_net:
                # La saisie négative continue son parcours normal afin de
                # corriger le brut et les assiettes ; seule sa contrepartie
                # nette est ajoutée hors cotisations et hors net imposable.
                primes_non_soumises.append(rappel_ijss_net)

            # Activité partielle (mêmes fonctions qu'au forfait jours) : les
            # heures chômées réduisent le Smic de la réduction générale ;
            # l'indemnité, revenu de remplacement, sort du circuit des primes.
            heures_chomees_saisie = heures_chomees_de_la_retenue(
                prime_id, libelle, montant, saisie.get("quantity")
            )
            heures_activite_partielle += heures_chomees_saisie
            if est_l_indemnite(prime_id, libelle):
                indemnite_ap = ligne_d_indemnite(libelle, montant)
                if indemnite_ap:
                    indemnites_remplacement.append(indemnite_ap)
                    calculs_des_indemnites.append(
                        (indemnite_ap, saisie.get(CLE_CALCUL_INDEMNITE))
                    )
                continue

            if cle == "notes_de_frais" and montant > 0:
                _exo, reint, _plafond = appliquer_exoneration_note_frais(
                    saisie, contexte.baremes.get("frais_pro")
                )
                if reint > 0:
                    primes_soumises.append(
                        {
                            "libelle": f"Réintégration NDF {libelle}",
                            "montant": reint,
                            "prime_id": "reintegration_ndf",
                        }
                    )
                if _exo and _exo > 0 and _plafond is not None:
                    montant = _exo

            montant, reint_panier, colonnes_panier = panier_non_soumis_plafonne(
                saisie, prime_id, libelle, montant, contexte.baremes.get("frais_pro")
            )
            if reint_panier:
                primes_soumises.append(reint_panier)

            regles = catalogue_primes.get(prime_id)
            if regles:
                soumise_cotis = regles.get("soumise_a_cotisations", True)
                soumise_impot_par_defaut = regles.get("soumise_a_impot", True)
            else:
                soumise_cotis = saisie.get(
                    "soumise_a_cotisations", saisie.get("soumise_a_csg", True)
                )
                soumise_impot_par_defaut = saisie.get("soumise_a_impot", True)

            prime_calculee = lier_a_la_saisie(
                {
                    "libelle": libelle,
                    "montant": montant,
                    "prime_id": prime_id,
                },
                saisie,
            )
            prime_calculee.update(heures_et_taux(montant, heures_chomees_saisie))
            # Variable générée par une règle : sa quantité et son taux (03/12).
            prime_calculee.update(saisie.get("base_et_taux") or {})
            # Panier : nombre et montant unitaire en base et taux (L19, 26/11).
            prime_calculee.update(colonnes_panier)
            if not soumise_cotis and est_une_ppv(prime_id, libelle):
                # PPV, du catalogue ou saisie par son nom : effectif des seuils,
                # 3 Smic, plafond annuel et nombre de primes (`engine.ppv`).
                rangee = classer_ppv(
                    prime_calculee,
                    effectif=effectif_entreprise,
                    donnees=donnees_ppv,
                    smic_horaire=contexte.smic_horaire,
                    heures_mensuelles=heures_mensuelles_ppv,
                    annee=year,
                    mois=month,
                )
                primes_non_soumises.extend(rangee.non_soumises)
                primes_soumises_impot.extend(rangee.soumises_impot)
                ppv_hors_brut += sum(
                    float(p.get("montant") or 0.0)
                    for p in (*rangee.non_soumises, *rangee.soumises_impot)
                )
                primes_soumises.extend(rangee.soumises)
                lignes_cotisations_ppv.extend(rangee.lignes_cotisations)
                contexte.alertes_baremes.extend(rangee.alertes)
            elif soumise_cotis:
                primes_soumises.append(prime_calculee)
                if not soumise_impot_par_defaut:
                    from app.modules.payroll.engine.controles_convention import (
                        alerte_prime_soumise_imposee,
                    )

                    contexte.alertes_baremes.append(alerte_prime_soumise_imposee(libelle))
            elif soumise_impot_par_defaut:
                primes_soumises_impot.append(prime_calculee)
            else:
                primes_non_soumises.append(prime_calculee)

    for indemnite in indemnites_remplacement:
        indemnite.update(heures_et_taux(indemnite["montant"], heures_activite_partielle))

    # --- Participation / intéressement (part numéraire) : régime CSG 9,7 % seule ---
    # Exonéré de cotisations sociales, soumis à CSG/CRDS (6,8 % déductible + 2,9 %
    # non déductible) ; part numéraire imposable à l'IR. Traité hors des buckets de
    # primes (pas de cotisations classiques) et injecté dans le calcul des nets.
    from app.modules.participation.domain.bulletin_rules import (
        compute_participation_csg,
    )

    participations_calc: List[Dict[str, Any]] = []
    for part in saisie_du_mois.get("participations", []) or []:
        brut_part = float(part.get("brut") or part.get("montant") or 0.0)
        if brut_part <= 0:
            continue
        part_pee = float(part.get("part_pee") or 0.0)
        non_ded, ded, total = compute_participation_csg(brut_part)
        participations_calc.append(
            {
                "libelle": part.get("libelle") or "Participation",
                "brut": round(brut_part, 2),
                "part_pee": round(part_pee, 2),
                "csg_deductible": float(ded),
                "csg_non_deductible": float(non_ded),
                "csg_total": float(total),
                "acompte": float(part.get("acompte") or 0.0),
            }
        )

    debut_maintien = debut_sous_contrat(contexte, date_debut_periode)
    arret_prefetch = _extraire_arret_pour_maintien(
        calendrier_etendu, contexte, debut_maintien, date_fin_periode
    )
    poser_les_arrets_connus(arret_prefetch, company_id, employee_id, year, month)
    contexte.arret_du_mois = arret_prefetch  # alerte de report des congés (L3141-19-3)
    if company_id:
        from app.modules.modulation.application.payroll_hook import (
            compute_pay_smoothing_gain,
        )

        heures_mens = (contexte.duree_hebdo_contrat * 52) / 12
        taux_est = (
            contexte.salaire_base_mensuel / heures_mens if heures_mens > 0 else 0.0
        )
        contexte.modulation_smoothing_gain = compute_pay_smoothing_gain(
            str(company_id), year, month, taux_est
        )
    jours_maintien = prefetch_jours_maintien_prime(
        company_id=company_id,
        contexte=contexte,
        arret_data=arret_prefetch,
        date_debut_periode=debut_maintien,
        date_fin_periode=date_fin_periode,
        saisie_du_mois=saisie_du_mois,
    )
    # Arrêt reporté du bulletin précédent : ses jours maintenus gardent la prime
    # d'ancienneté, les autres la retirent, à leur date (CCN métallurgie, art.
    # 91.1.3 et 142). Le maintien et les IJ se calculent après le brut.
    jours_maintien_prime: set = set(jours_maintien) | jours_reportes_maintenus(
        calendrier_etendu,
        contexte,
        company_id=company_id,
        employee_id=employee_id,
        year=year,
        month=month,
        saisie_du_mois=saisie_du_mois,
        avec_arret_du_mois=bool(company_id and arret_prefetch),
    )

    hs_conj_decl = saisie_du_mois.get("heures_supplementaires_conjoncturelles")
    hs_conj_decl_50 = saisie_du_mois.get("heures_supplementaires_conjoncturelles_50")
    # Déclarées depuis le bulletin : transmises même nulles, le moteur les fait
    # primer sans condition (cf. `calcul_brut`).
    declaration_bulletin = bool(saisie_du_mois.get("heures_sup_declarees_au_bulletin"))
    if declaration_bulletin or (hs_conj_decl is not None and float(hs_conj_decl or 0) > 0) or (
        hs_conj_decl_50 is not None and float(hs_conj_decl_50 or 0) > 0
    ):
        saisie_mois_contexte = contexte.contrat.setdefault("saisie_du_mois", {})
        if declaration_bulletin:
            saisie_mois_contexte["heures_sup_declarees_au_bulletin"] = True
        saisie_mois_contexte["heures_supplementaires_conjoncturelles"] = float(
            hs_conj_decl or 0
        )
        saisie_mois_contexte["heures_supplementaires_conjoncturelles_50"] = float(
            hs_conj_decl_50 or 0
        )

    if saisie_du_mois.get(CLE_REGULARISATIONS_HEURES):
        contexte.contrat.setdefault("saisie_du_mois", {})[CLE_REGULARISATIONS_HEURES] = (
            saisie_du_mois[CLE_REGULARISATIONS_HEURES]
        )
    if saisie_du_mois.get(CLE_HEURES_COMPLEMENTAIRES_DECLAREES) is not None:
        contexte.contrat.setdefault("saisie_du_mois", {})[CLE_HEURES_COMPLEMENTAIRES_DECLAREES] = (
            saisie_du_mois[CLE_HEURES_COMPLEMENTAIRES_DECLAREES]
        )
    if saisie_du_mois.get(CLE_COMPLEMENTAIRES_DU_COMPTEUR) is not None:
        contexte.contrat.setdefault("saisie_du_mois", {})[CLE_COMPLEMENTAIRES_DU_COMPTEUR] = (
            saisie_du_mois[CLE_COMPLEMENTAIRES_DU_COMPTEUR]
        )

    # Nombre de jours couverts (travail, congés payés, école) dans le
    # calendrier BRUT du mois (avant analyse) : sert uniquement à détecter
    # une absence couvrant
    # l'intégralité du mois calendaire (cf. docstring `calculer_salaire_brut`)
    # — ne PAS remplacer par les accumulateurs d'heures travaillées du calcul
    # lui-même, qui sont toujours à 0 pour un salarié "heures" (régression
    # salarié 130 déjà rencontrée). Les congés payés DOIVENT aussi compter comme
    # "couvert" (≠ absence intégrale) : un salarié entièrement en CP ce mois
    # a également 0 jour "travail" au planning mais est rémunéré normalement
    # via l'indemnité de CP — sans cette exclusion, le complément "absence
    # intégrale" se déclenchait à tort et écrasait son brut (régression
    # salarié 059, Mont Blanc Composite, détectée à la vérification anti-
    # régression après le fix salarié 130).
    nb_jours_travail_planifies = None
    chemin_calendrier_prevu_mois = employee_path / "calendriers" / f"{month:02d}.json"
    if chemin_calendrier_prevu_mois.exists():
        try:
            calendrier_prevu_mois = json.loads(
                chemin_calendrier_prevu_mois.read_text(encoding="utf-8")
            ).get("calendrier_prevu", [])
            nb_jours_travail_planifies = sum(
                1 for j in calendrier_prevu_mois if isinstance(j, dict) and jour_couvert(j)
            )
        except (json.JSONDecodeError, OSError):
            nb_jours_travail_planifies = None

    resultat_brut = calculer_salaire_brut(
        contexte,
        calendrier_saisie=calendrier_etendu,
        date_debut_periode=date_debut_periode,
        date_fin_periode=date_fin_periode,
        primes_saisies=primes_soumises,
        jours_maintien=jours_maintien_prime,
        nb_jours_travail_planifies=nb_jours_travail_planifies,
        date_debut_variables=date_debut_variables,
        date_fin_variables=date_fin_variables,
        # Mois d'entrée ou de sortie : les heures de l'horaire du salarié sur
        # les jours sous contrat (cf. `engine.heures_prevues`).
        jours_prevus=jours_prevus_autour_du_mois(employee_path, year, month),
    )
    salaire_brut_calcule = resultat_brut["salaire_brut_total"]
    details_brut = resultat_brut["lignes_composants_brut"]
    remuneration_hs = resultat_brut["remuneration_brute_heures_supp"]
    total_heures_supp = resultat_brut["total_heures_supp"]
    # La prime d'ancienneté du mois, maintenant connue, entre dans l'assiette des
    # indemnités d'activité partielle calculées au calendrier (R5122-18) ; le
    # SMIC des barèmes du mois fait leur plafond et le SMIC du temps partiel.
    for indemnite_ap, calcul_ap in calculs_des_indemnites:
        indemnite_avec_la_prime(
            indemnite_ap,
            calcul_ap,
            getattr(contexte, "prime_anciennete_plein_mois", None),
            smic_horaire=contexte.smic_horaire,
        )

    if shift_payroll_summary:
        # Garde-fou : ne pas cumuler avec une règle per_night_hour (monthly_inputs)
        # sur la même population — préférer ce chemin planning OU la règle variable.
        heures_mens = (contexte.duree_hebdo_contrat * 52) / 12
        taux_horaire = (
            contexte.salaire_base_mensuel / heures_mens if heures_mens > 0 else 0.0
        )
        night_hours = float(shift_payroll_summary.get("night_hours") or 0)
        night_rate = float(shift_payroll_summary.get("night_majoration_rate") or 0.5)
        paid_break = float(shift_payroll_summary.get("paid_break_hours") or 0)
        if night_hours > 0 and taux_horaire > 0:
            # La ligne ne paie que la majoration (les heures sont déjà dans le
            # salaire de base) : son taux est la majoration, pas 1 + majoration,
            # pour que base × taux = montant (03/12).
            taux_nuit = round(taux_horaire * night_rate, 4)
            gain_nuit = round(night_hours * taux_horaire * night_rate, 2)
            details_brut.append(
                {
                    "libelle": f"Heures de nuit majorées à {night_rate * 100:.0f}%",
                    "quantite": night_hours,
                    "taux": taux_nuit,
                    "gain": gain_nuit,
                    "perte": None,
                }
            )
            salaire_brut_calcule = round(salaire_brut_calcule + gain_nuit, 2)
        if paid_break > 0 and taux_horaire > 0:
            include_paid_break_line = True
            if company_id:
                from app.modules.planning.infrastructure.repository import (
                    planning_repository,
                )

                planning_settings = planning_repository.get_company_planning_settings(
                    str(company_id)
                )
                if planning_settings and planning_settings.get(
                    "paid_breaks_included_in_base", False
                ):
                    include_paid_break_line = False
            if include_paid_break_line:
                gain_pause = round(paid_break * taux_horaire, 2)
                details_brut.append(
                    {
                        "libelle": "Pause rémunérée (planning)",
                        "quantite": paid_break,
                        "taux": round(taux_horaire, 4),
                        "gain": gain_pause,
                        "perte": None,
                    }
                )
                salaire_brut_calcule = round(salaire_brut_calcule + gain_pause, 2)

    if modulation_result and modulation_result.compteur_reporte is not None:
        # Comme l'ancien logiciel (« SOLDE MODUL. au 20/09 = 14h ») : le solde du
        # compteur de modulation à la fin de la fenêtre, en ligne d'information.
        from app.modules.modulation.domain.compteur_reporte import (
            alerte_periode_en_semaines,
        )
        from app.modules.modulation.domain.hour_account_rules import heures_en_texte
        from app.modules.payroll.application.planning_apres_sortie import date_de_sortie

        # Mois de sortie : la période s'arrête au dernier jour du contrat.
        alerte_periode = alerte_periode_en_semaines(
            date_fin_variables,
            sortie=date_de_sortie(
                ((contexte.contrat or {}).get("contrat") or {}).get("date_sortie")
            ),
        )
        if alerte_periode is not None and isinstance(contexte.alertes_baremes, list):
            contexte.alertes_baremes.append(alerte_periode)
        from app.modules.modulation.domain.compteur_reporte import (
            CLE_BILAN_DES_SEMAINES,
            alerte_fin_de_periode,
            alerte_repos_non_comptes,
        )

        alerte_fin = alerte_fin_de_periode(modulation_result.compteur_reporte)
        if alerte_fin is not None and isinstance(contexte.alertes_baremes, list):
            contexte.alertes_baremes.append(alerte_fin)

        bilan_du_mois = saisie_du_mois.get(CLE_BILAN_DES_SEMAINES) or {}
        alerte_repos = alerte_repos_non_comptes(
            bilan_du_mois.get("repos_non_comptes") if isinstance(bilan_du_mois, dict) else None
        )
        if alerte_repos is not None and isinstance(contexte.alertes_baremes, list):
            contexte.alertes_baremes.append(alerte_repos)
        details_brut.append(
            {
                "libelle": (
                    f"Solde modulation au {date_fin_variables:%d/%m} : "
                    f"{heures_en_texte(modulation_result.compteur_reporte['solde_apres'])}"
                ),
                "quantite": None,
                "taux": None,
                "gain": None,
                "perte": None,
                "is_informative": True,
            }
        )
    if modulation_result and modulation_result.hs_credited > 0:
        details_brut.append(
            {
                "libelle": "Heures sup mises au compteur de récupération",
                "quantite": modulation_result.hs_credited,
                "taux": None,
                "gain": None,
                "perte": None,
                "is_informative": True,
            }
        )

    # Moteur maintien (arrêt maladie typé) — sans company_id pas d’accès paramètres entreprise.
    # Le maintien employeur est réinjecté dans le brut cotisable ci-dessous, puis
    # les cotisations et la RGDU sont calculées sur le brut corrigé ; les IJSS
    # subrogées sont ajoutées au net avec leur CSG/CRDS.
    resultats_maintien: Dict[str, Any] | None = None
    if company_id:
        arret_data = arret_prefetch
        if arret_data:
            override = saisie_du_mois.get("ijss_brut_override")
            if override is not None:
                arret_data["ijss_brut_override"] = override
            if saisie_du_mois.get("maintien_base_ouvree"):
                # Saisie « IJSS override » : reconstitution d'un bulletin Cegid.
                arret_data["maintien_base_ouvree"] = True
                arret_data["ijss_releve_du_bulletin"] = True
            try:
                from app.modules.maintenance_settings.application.queries import (
                    get_maintenance_settings,
                )
                from app.modules.payroll.engine.maintien_salaire_service import (
                    calculer_maintien,
                )

                settings_maintien = get_maintenance_settings(company_id)
                settings_dict = settings_maintien.model_dump(mode="json")
                if settings_dict.get("paid_waiting_days_per_year") and employee_id:
                    arret_data["arrets_annee"] = arrets_de_l_annee(
                        str(employee_id), year, month
                    )
                poser_salaires_de_reference(arret_data, employee_id)
                resultats_maintien = calculer_maintien(
                    arret_data,
                    contexte,
                    settings_dict,
                    debut_maintien,
                    date_fin_periode,
                )
                noter_l_arret_apres_la_sortie(arret_data, resultats_maintien)
            except Exception:
                logging.exception(
                    "Maintien de salaire non calculé (company_id=%s)", company_id
                )
                from app.modules.payroll.engine.replis import (
                    CODE_REPLI_MAINTIEN,
                    signaler_repli,
                )

                signaler_repli(contexte, CODE_REPLI_MAINTIEN)
                resultats_maintien = None

    # Arrêt maladie : recomposer le brut (maintien employeur soumis cotisations)
    # AVANT cotisations/RGDU ; préparer les IJSS subrogées et leur CSG/CRDS.
    lignes_csg_ijss, ijss_imposables, brut_modifie = _appliquer_maintien_arret_maladie(
        contexte, resultats_maintien, details_brut
    )
    # Arrêt reporté du bulletin précédent : son maintien et ses IJ, calculés
    # sur ses seules dates, une ligne de chaque par arrêt (Elsa, 26/11).
    effet_du_report = appliquer_les_arrets_reportes(
        contexte,
        calendrier_etendu,
        details_brut,
        lignes_csg_ijss,
        ijss_imposables,
        company_id=company_id,
        employee_id=employee_id,
        year=year,
        month=month,
        saisie_du_mois=saisie_du_mois,
        avec_arret_du_mois=resultats_maintien is not None,
    )
    lignes_csg_ijss = effet_du_report.lignes_csg_ijss
    ijss_imposables = effet_du_report.ijss_imposables
    brut_modifie = brut_modifie or effet_du_report.brut_modifie
    # Lignes de gain posées après le calcul du brut (nuit, pause, maintien) :
    # corrigées ici, puis le brut se refait sur les lignes.
    effet_gains = corriger_les_lignes_de_gain(details_brut, contexte.corrections_du_mois)
    if effet_gains.corrigees:
        brut_modifie = True
        synchroniser_le_maintien(resultats_maintien, details_brut)
    # Indemnités d'activité partielle : revenu de remplacement exonéré de
    # cotisations, imposable. Ajoutées comme les IJSS via `ijss_imposables` (→
    # net imposable + net à payer + MNS). Leur CSG/CRDS, écrêtée au Smic, est
    # posée après les cotisations (`lignes_csg_de_l_indemnite`). L'ancienne
    # note « pas de CSG, vérifié chez LEWIS en juin » reposait sur deux salariés
    # dont Quadra annule la CSG par l'écrêtement ; les autres la paient (17/11).
    if indemnites_remplacement:
        ijss_imposables = list(ijss_imposables) + list(indemnites_remplacement)
    if brut_modifie:
        salaire_brut_calcule = round(
            sum(
                (ligne.get("gain", 0.0) or 0.0)
                for ligne in details_brut
                if not ligne.get("is_sous_total")
            )
            - sum((ligne.get("perte", 0.0) or 0.0) for ligne in details_brut),
            2,
        )

    # Plafond SS réduit prorata temporis (entrée/sortie en cours de mois,
    # suspension du contrat sans rémunération), en jours calendaires.
    # Sur les événements retenus par la fenêtre des variables, pas sur tout le
    # calendrier étendu : une absence de la semaine rattachée au mois suivant
    # n'a pas réduit la paie de ce mois-ci, elle ne doit pas en réduire le
    # plafond. Sans ce filtre, salarié 140 tombait juste en janvier — 29/31 — mais
    # à cause de deux jours du 29 et 30 janvier, qui relèvent de février, et non
    # de ses vraies absences des 13 et 14.
    contexte.ratio_plafond_ss = ratio_plafond_periode(
        evenements_de_la_periode(
            calendrier_etendu,
            (date_debut_periode, date_fin_periode),
            (date_debut_variables, date_fin_variables),
        ),
        date_debut_periode,
        date_fin_periode,
        contexte,
        jours_maintenus=jours_maintenus_du_mois(jours_maintien, resultats_maintien),
        jours_prevus=jours_prevus_autour_du_mois(employee_path, year, month),
    )
    # Congé parental total : la mutuelle du mois est-elle due ? (L22, avant les cotisations)
    poser_la_mutuelle_du_conge_parental(
        contexte,
        calendrier_etendu,
        year,
        month,
        date_debut_periode,
        date_fin_periode,
        suspensions=saisie_du_mois.get(CLE_SUSPENSIONS_DU_SALARIE),
        jours_prevus=jours_prevus_autour_du_mois(employee_path, year, month),
    )
    # Heures sup nettes de la part perdue par une absence : c'est sur elles que
    # porte la déduction forfaitaire patronale (1,50 €/h sous 20 salariés), seul
    # usage de ce paramètre. Le cabinet la pose sur les heures restantes ; nous
    # la posions sur le total d'avant l'absence, et réclamions donc un peu trop
    # (Colorplast janvier : salarié 068 25,99 au lieu de 25,49, salarié 140 25,99 au
    # lieu de 24,38). Le SMIC de référence de la réduction générale ne passe pas
    # par ici : il retranche les absences séparément, sans double compte.
    heures_supp_nettes = round(
        max(
            0.0,
            float(total_heures_supp or 0.0)
            - float(resultat_brut.get("heures_sup_perdues_absence", 0.0) or 0.0),
        ),
        2,
    )
    lignes_cotisations, total_salarial = calculer_cotisations(
        contexte, salaire_brut_calcule, remuneration_hs, heures_supp_nettes
    )
    # Retenues du seul salaire : l'écrêtement de la CSG de l'activité partielle
    # compare le salaire net au Smic, sans la CSG des IJSS (hors du brut).
    total_salarial_du_salaire = total_salarial
    if lignes_csg_ijss:
        lignes_cotisations.extend(lignes_csg_ijss)
        total_salarial = round(
            total_salarial
            + sum(ligne.get("montant_salarial", 0.0) or 0.0 for ligne in lignes_csg_ijss),
            2,
        )
    if ijss_imposables:
        primes_soumises_impot = list(primes_soumises_impot) + ijss_imposables
    # Temps partiel : l'indemnité au plus le net horaire habituel (R5122-18,
    # 6e alinéa), connu une fois les retenues du salaire calculées. Avant la
    # CSG de l'indemnité et le net : ils prennent le montant borné.
    for indemnite_ap, calcul_ap in calculs_des_indemnites:
        indemnite_au_net_horaire(
            indemnite_ap,
            calcul_ap,
            net_horaire=net_horaire_habituel(
                contexte, calcul_ap, getattr(contexte, "prime_anciennete_plein_mois", None)
            ),
        )
    # Plancher (SMIC net publié) d'une table : un SMIC des barèmes qui n'y est
    # pas se dit sur le bulletin.
    alerte_smic_ap = alerte_smic_de_l_activite_partielle(
        calculs_des_indemnites, contexte.smic_horaire, year, month
    )
    if alerte_smic_ap and isinstance(contexte.alertes_baremes, list):
        contexte.alertes_baremes.append(alerte_smic_ap)
    # CSG/CRDS de l'indemnité d'activité partielle, écrêtée au Smic (même
    # fonction dans les deux moteurs).
    lignes_csg_ap = lignes_csg_de_l_indemnite(
        indemnites_remplacement,
        salaire_brut=salaire_brut_calcule,
        total_salarial=total_salarial_du_salaire,
        smic_horaire=contexte.smic_horaire,
        annee=year,
    )
    if lignes_csg_ap:
        lignes_cotisations.extend(lignes_csg_ap)
        total_salarial = round(
            total_salarial + sum(float(ligne["montant_salarial"]) for ligne in lignes_csg_ap), 2
        )

    # Participation : lignes d'affichage (gain brut + CSG/CRDS) sans impacter le
    # brut cotisable ni le total des cotisations salariales de salaire.
    for part in participations_calc:
        details_brut.append(
            {
                "libelle": f"{part['libelle']} (brut, exonéré de cotisations)",
                "quantite": None,
                "taux": None,
                "gain": part["brut"],
                "perte": None,
                "is_informative": True,
            }
        )
        lignes_cotisations.append(
            {
                "libelle": f"CSG déductible — {part['libelle']}",
                "base": part["brut"],
                # Taux stocké en fraction (le template l'affiche ×100).
                "taux_salarial": 0.068,
                "taux_patronal": 0.0,
                "montant_salarial": part["csg_deductible"],
                "montant_patronal": 0.0,
                "is_participation": True,
            }
        )
        lignes_cotisations.append(
            {
                "libelle": f"CSG/CRDS non déductible — {part['libelle']}",
                "base": part["brut"],
                "taux_salarial": 0.029,
                "taux_patronal": 0.0,
                "montant_salarial": part["csg_non_deductible"],
                "montant_patronal": 0.0,
                "is_participation": True,
            }
        )

    # CSG/CRDS (et forfait social) des PPV non exonérées de tout : lignes du
    # bulletin, hors du total des cotisations du salaire (comme la participation).
    lignes_cotisations.extend(lignes_cotisations_ppv)

    duree_contrat_hebdo = contexte.duree_hebdo_contrat
    jours_ouvrables_du_mois = sum(
        1 for jour in calendrier_du_mois if jour.get("type") not in ["weekend"]
    )
    heures_theoriques_du_mois = jours_ouvrables_du_mois * (duree_contrat_hebdo / 5)
    jours_de_conges = sum(
        1 for jour in calendrier_du_mois if jour.get("type") == "conges_payes"
    )
    heures_dues_hors_conges = heures_theoriques_du_mois - (
        jours_de_conges * (duree_contrat_hebdo / 5)
    )
    heures_travaillees_reelles = sum(
        j.get("heures", 0) for j in calendrier_du_mois if j.get("type") == "travail"
    )
    heures_sup_conjoncturelles_mois = max(
        0, heures_travaillees_reelles - heures_dues_hors_conges
    )
    heures_contractuelles_mois = (duree_contrat_hebdo * 52) / 12
    total_heures_mois = heures_contractuelles_mois + heures_sup_conjoncturelles_mois

    # Heures rémunérées pour le SMIC de référence de la réduction générale :
    # base LÉGALE (min contrat/légal) + TOUTES les heures supp (`total_heures_supp`,
    # fiable quel que soit le canal — calendrier ou saisies manuelles) + heures
    # complémentaires, MOINS les heures d'absence non rémunérée. Ne pas
    # réutiliser `heures_sup_conjoncturelles_mois` (issue du seul calendrier :
    # nulle quand les HS sont saisies manuellement).
    #
    # Le SMIC de référence est proportionnel aux heures rémunérées : une heure
    # d'absence non payée doit en sortir, sinon la réduction est surévaluée
    # (Colorplast janvier 2026 : salarié 068 643,01 au lieu de 609,61, salarié 140
    # 689,65 au lieu de 582,21 — cf. `data/colorplast/rapprochements/2026-09-14-colorplast-janvier-2026-ligne-a-ligne.md`).
    #
    # Sur un mois d'entrée ou de sortie, la base n'est pas celle d'un mois plein
    # mais les seules heures dues, que le calcul du brut expose (salarié 086, embauché
    # le 23/03/2026 : 47,50 h et non 151,67, pour 50,50 h de période chez Quadra).
    heures_legales_mois = (lc.DUREE_LEGALE_HEBDO * 52) / 12
    # Le 0 d'un calcul sans heures de base vaut « non renseigné » ; celui d'une correction
    # à la main est une vraie valeur, le SMIC de référence la suit (R-181).
    heures_base_mois = float(
        resultat_brut.get("heures_base_remunerees")
        if resultat_brut.get("heures_base_corrigees")
        else resultat_brut.get("heures_base_remunerees")
        or min(heures_contractuelles_mois, heures_legales_mois)
    )
    # Un arrêt de travail ne sort du SMIC de référence qu'à proportion de ce que
    # l'employeur NE maintient PAS (salarié 086 et salarié 130, Colorplast, mai 2026 :
    # 347 € d'allègement réclamés sur des heures que personne n'a payées). Le maintien
    # se rapporte à la retenue de l'arrêt, base et part d'heures sup structurelles ;
    # un mois au salaire retenu en entier, au salaire du mois complet
    # (`heures_reduction_generale`, BOSS allègements § 750 à 790).
    # Le maintien des arrêts reportés répond à leurs heures, retenues ici aussi.
    # Les indemnités complémentaires de prévoyance de la paie comptent comme lui (BOSS,
    # allègements généraux, mise à jour du 1er juillet 2024).
    maintien_verse = (
        float(((resultats_maintien or {}).get("maintien", {}) or {}).get("maintien_verse") or 0.0)
        + effet_du_report.maintien_verse
        + ij_complementaires_de_prevoyance(primes_soumises)
    )
    signaler_ij_prevoyance_en_prime_libre(contexte, primes_soumises)
    # Le maintien d'arrêts passés, payé ce mois-ci, en rétablit les heures (BOSS § 800).
    heures_retablies_par_rappels = heures_retablies_par_les_rappels_de_maintien(
        primes_soumises, heures_contractuelles_mois, salaire_du_mois_complet(contexte)
    )
    signaler_rappels_de_maintien_en_prime_libre(contexte, primes_soumises)

    heures_remunerees_reduction = heures_remunerees_pour_la_reduction(
        heures_base_mois=heures_base_mois,
        heures_activite_partielle=heures_activite_partielle,
        heures_absence_non_payees=float(resultat_brut.get("heures_absence_non_payees", 0.0) or 0.0),
        heures_arret=float(resultat_brut.get("heures_arret_deduites") or 0.0),
        retenue_arret_base=float(resultat_brut.get("deduction_arret_maladie") or 0.0),
        retenue_arret_heures_sup=float(resultat_brut.get("retenue_hs_des_arrets") or 0.0),
        maintien_verse=maintien_verse,
        total_heures_supp=float(total_heures_supp or 0.0),
        heures_sup_conjoncturelles=float(resultat_brut.get("heures_sup_conjoncturelles", 0.0) or 0.0),
        heures_complementaires=float(resultat_brut.get("heures_complementaires", 0.0) or 0.0),
        heures_normales_regularisees=float(resultat_brut.get("heures_normales_regularisees", 0.0) or 0.0),
        heures_retablies_par_rappels=heures_retablies_par_rappels,
        salaire_retenu_en_entier=bool(resultat_brut.get("salaire_retenu_en_entier")),
        # Salaire de la période sous contrat (mois d'entrée ou de sortie proratisé).
        salaire_du_mois_complet=float(
            resultat_brut.get("salaire_du_mois_sous_contrat") or salaire_du_mois_complet(contexte)
        ),
        heures_hors_contrat=float(resultat_brut.get("heures_hors_contrat") or 0.0),
        heures_arret_d_autres_mois=float(resultat_brut.get("heures_arret_d_autres_mois") or 0.0),
        retenue_arret_d_autres_mois=float(resultat_brut.get("retenue_arret_d_autres_mois") or 0.0),
        maintien_d_autres_mois=float(effet_du_report.maintien_verse or 0.0),
    )

    ligne_exoneration_jei = calculer_exoneration_jei(
        contexte,
        lignes_cotisations,
        total_heures_mois,
        company_id=company_id,
        employee_id=employee_id,
        year=year,
        month=month,
        exonerations_repo=jei_exonerations_repository
        if company_id and employee_id
        else None,
    )
    if ligne_exoneration_jei:
        lignes_cotisations.append(ligne_exoneration_jei)

    ligne_reduction_generale = None
    if not jei_applicable(contexte, year, month):
        ligne_reduction_generale = calculer_reduction_generale(
            contexte, salaire_brut_calcule, heures_remunerees_reduction,
            ppv_mois=ppv_hors_brut,
        )
        signaler_ecart_d_ouverture_au_premier_mois(contexte, company_id, year, month)
        if ligne_reduction_generale:
            lignes_cotisations.append(ligne_reduction_generale)

    # Cotisations posées après `calculer_cotisations` (CSG des IJSS, JEI) :
    # corrigées ici ; la réduction générale l'a été à son calcul.
    effet_cotisations = corriger_les_lignes_de_cotisation(lignes_cotisations, contexte.corrections_du_mois)
    if effet_cotisations.salarial:
        total_salarial = round(total_salarial + effet_cotisations.salarial, 2)

    # Régularisations de cotisation saisies à la main : après la réduction
    # générale, qui ne doit pas les lire ; avant le net, qui lit le total
    # salarial et non les lignes.
    effet_regul = ajouter_regularisations(lignes_cotisations, total_salarial, saisie_du_mois)
    total_salarial = effet_regul.total_salarial

    resultats_nets = calculer_net_et_impot(
        contexte,
        salaire_brut_calcule,
        lignes_cotisations,
        total_salarial,
        primes_non_soumises,
        remuneration_hs,
        montant_acompte,
        primes_soumises_impot,
        participations_calc,
    )
    if participations_calc:
        resultats_nets["participations"] = participations_calc

    taux_vm = (
        contexte.entreprise.get("parametres_paie", {})
        .get("taux_specifiques", {})
        .get("taux_versement_mobilite")
    )
    alerte_vm = comparer_taux_vm_entreprise(
        taux_vm,
        contexte.baremes.get("taux_vmrr"),
        commune=commune_entreprise_depuis_donnees(contexte.entreprise),
    )
    if alerte_vm:
        contexte.alertes_baremes.append(alerte_vm)

    contexte.evenements_paie = calendrier_etendu

    if contexte.exit_indemnities:
        bulletin_final = creer_bulletin_sortie(
            contexte,
            salaire_brut_calcule,
            details_brut,
            lignes_cotisations,
            resultats_nets,
            primes_non_soumises,
            contexte.exit_indemnities,
            year,
            month,
            resultats_maintien=resultats_maintien,
        )
    else:
        bulletin_final = creer_bulletin_final(
            contexte,
            salaire_brut_calcule,
            details_brut,
            lignes_cotisations,
            resultats_nets,
            primes_non_soumises,
            year,
            month,
            resultats_maintien=resultats_maintien,
            primes_soumises_impot=primes_soumises_impot,
        )

    # Règle 7 : une correction qui n'a pas trouvé sa ligne reste sur le bulletin.
    poser_les_corrections_en_attente(bulletin_final, contexte.corrections_du_mois)
    # Les jours d'arrêt que ce bulletin a traités : le suivant reprend les autres.
    poser_la_trace(
        bulletin_final,
        calendrier_etendu,
        date_debut_periode,
        date_fin_periode,
        saisie_du_mois,
        effet_du_report.blocs,
        contexte=contexte,
        bornes_variables=(date_debut_variables, date_fin_variables),
    )

    # SMIC du mois du bulletin (palier daté), pas la valeur du jour.
    smic_calcule_mois = contexte.smic_horaire * total_heures_mois
    pss_du_mois = contexte.baremes.get("pss", {}).get("mensuel", 0.0)
    mettre_a_jour_cumuls(
        contexte,
        salaire_brut_calcule,
        remuneration_hs,
        resultats_nets,
        ligne_reduction_generale,
        month,
        smic_calcule_mois,
        pss_du_mois,
        employee_path,
        # Heures sup du mois, nettes de la part perdue par une absence : c'est
        # le « Cumul h. sup » imprimé (salarié 068 16,97 et non 17,33 en janvier), et
        # la même valeur que celle qui porte la déduction forfaitaire patronale.
        heures_supplementaires_mois=heures_supp_nettes,
        # Exactement les heures qui ont servi au SMIC de référence de la
        # réduction générale ci-dessus. Le compteur partait des seules heures
        # contractuelles, sans les heures sup conjoncturelles : le « Cumul
        # heures » imprimé était faux (salarié 044 169,00 au lieu de 189,50, retour
        # de Gaëlle), et surtout le cumul repris le mois suivant par la
        # régularisation progressive de la réduction repartait trop bas.
        # Les deux figures doivent être la même.
        heures_remunerees_mois=heures_remunerees_reduction,
        regularisation_reduction_generale=effet_regul.reduction_generale,
    )

    chemin_cumuls_mis_a_jour = employee_path / "cumuls" / f"{month:02d}.json"
    if chemin_cumuls_mis_a_jour.exists():
        bulletin_final["cumuls"] = json.loads(
            chemin_cumuls_mis_a_jour.read_text(encoding="utf-8")
        )

    from app.modules.payroll.documents.absences_payees import CLE_ABSENCES_PAYEES
    from app.modules.payroll.documents.bulletin_view import construire_vue_bulletin
    from app.modules.payroll.domain.report_nap_negatif import CLE_BULLETIN

    for cle in (CLE_BULLETIN, CLE_ABSENCES_PAYEES):
        if saisie_du_mois.get(cle):
            bulletin_final[cle] = saisie_du_mois[cle]

    # En bac à sable, pas d'impression : le PDF serait jeté sans être lu, et
    # il coûtait la moitié d'un essai du brut d'une prime (lot 31).
    if persister:
        templates_dir = engine_root / "templates"
        env = Environment(loader=FileSystemLoader(str(templates_dir)))
        template = env.get_template("template_bulletin.html")
        html_genere = template.render(vue=construire_vue_bulletin(bulletin_final))

        pdf_filename = (
            employee_path
            / "bulletins"
            / f"Bulletin_{employee_folder_name}_{month:02d}-{year}.pdf"
        )
        pdf_filename.parent.mkdir(parents=True, exist_ok=True)
        # Le HTML imprimé est gardé à côté du PDF : l'enrichissement ne réimprime
        # que si le bulletin à imprimer a changé (lot 43).
        from app.modules.payroll.documents.pdf_du_bulletin import imprimer_le_bulletin

        imprimer_le_bulletin(html_genere, pdf_filename, base_url=str(engine_root))

    if employee_id and persister:
        from app.modules.cet.application.payroll_hook import (
            apply_cet_cp_debits_for_payroll,
            finalize_cet_payroll_application,
        )
        from app.modules.modulation.application.payroll_hook import (
            finalize_modulation_payroll_application,
        )

        if modulation_movement_ids:
            finalize_modulation_payroll_application(
                modulation_movement_ids,
                employee_id=employee_id,
                year=year,
                month=month,
            )
        if cet_movement_ids:
            finalize_cet_payroll_application(cet_movement_ids)
        if cet_withdrawal_ids:
            finalize_cet_payroll_application(cet_withdrawal_ids)
        apply_cet_cp_debits_for_payroll(employee_id, year, month)

    if modulation_result:
        bulletin_final["modulation_account"] = {
            "hs_realisees": modulation_result.hs_realisees,
            "hs_credited": modulation_result.hs_credited,
            "hs_paid": modulation_result.hs_paid,
        }
        if modulation_result.compteur_reporte is not None:
            bulletin_final["modulation_account"]["compteur_reporte"] = (
                modulation_result.compteur_reporte
            )
        if modulation_result.regle:
            # Compteur ouvert : ce que la carte du bulletin lit. Rien de plus pour
            # une société sans compteur, dont le bulletin ne change pas.
            bulletin_final["modulation_account"].update(
                {
                    "repos_credite": modulation_result.repos_credite,
                    "paye_ce_mois": modulation_result.paye_ce_mois,
                    "au_compteur_ce_mois": modulation_result.au_compteur_ce_mois,
                    "regle": modulation_result.regle,
                }
            )

    return bulletin_final
