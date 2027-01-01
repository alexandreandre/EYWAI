"""Annoter les bulletins périmés et assembler l'empreinte depuis les lectures.

Les lectures sont groupées par salarié (calendriers de la fenêtre, absences,
saisies des mois demandés, fiche, société, notes de frais, et les compléments :
mutuelles, départs, congés, salaire daté, réglages société) — pas une requête
par bulletin. L'empreinte à la génération réutilise les mêmes pièces déjà
lues par le générateur, sans aller relire la base ; seuls les compléments
sont relus, après le calcul, par les mêmes lectures que la liste.
"""

from __future__ import annotations

import calendar
import hashlib
import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import date
from typing import Any, Callable, Iterable, Mapping, Sequence

from app.modules.payroll.engine.valorisation_conges import CLE_VALORISATION_CONGES, parametres_pour_empreinte
from app.modules.payroll.engine.methode_retenue_absence import CLE_METHODE_RETENUE, parametres_de_retenue
from app.modules.collective_agreements.domain.convention_datee import classification_du_mois
from app.modules.dsn_export.domain.changement_temps_travail import (
    CLE as CLE_CHANGEMENT_TEMPS_TRAVAIL,
)
from app.modules.employees.domain.duree_datee import (
    CLE_DUREES,
    fiche_du_mois as duree_du_mois_sur_la_fiche,
    seuils_du_bulletin,
)
from app.shared.domain.effectif_seuils import effectif_retenu, palier_effectif
from app.shared.pas_taux import zone_du_code_postal
from app.modules.payroll.engine.baremes_loader import SEUIL_EFFECTIF_VERSEMENT_MOBILITE
from app.modules.payroll.application.compensation_semaines import CLE_REGLAGE
from app.modules.payroll.application.monthly_specificites import (
    resolve_monthly_specificites,
)
from app.modules.payroll.domain.empreinte_entrees import (
    CLE_COMPTEUR_DU_BULLETIN,
    CLE_COMPTEUR_VERIFIE,
    CLES_DU_COMPTEUR,
    MESSAGE_A_REGENERER,
    PARTIE_COMPTEUR,
    PARTIE_FICHE,
    PARTIE_REGLAGES_COMPTEUR,
    a_recalculer,
    construire_entrees,
    ecart_au_centime,
    empreinte,
    empreinte_complementaire_stockee,
    empreinte_complementaire_valide,
    empreinte_cumuls,
    empreinte_partie,
    etat_a_recalculer,
    message_a_recalculer,
    message_mois_d_avant_a_recalculer,
    mois_de_la_fenetre,
    noms_des_parties,
    parties_changees,
    poser_empreinte,
    poser_empreinte_complementaire,
    solde_lu,
    variation_du_compteur,
)
from app.modules.payroll.infrastructure.empreinte_entrees_queries import (
    Complements,
    LecturesEmpreinte,
    lire_bulletin_enregistre,
    lire_complements,
    lire_empreintes_des_bulletins,
    lire_lectures_salarie,
    lire_mouvements_du_compteur,
    poser_empreintes_verifiees,
)
from app.shared.domain.employment_rules import (
    is_forfait_jour,
    mois_du_contrat_en_cours,
    premier_mois_du_contrat,
)

logger = logging.getLogger(__name__)

_CLES_FICHE = (
    "salaire_de_base",
    "classification_conventionnelle",
    "duree_hebdomadaire",
    "is_temps_partiel",
    "statut",
    "is_forfait_jour",
    "hire_date",
    "seniority_reference_date",
    "prior_service_months",
    "contract_end_date",
    "contract_type",
    "elements_variables",
    "avantages_en_nature",
    "specificites_paie",
    "job_title",
    "date_conclusion_contrat",
    "date_debut_execution",
    "exit_last_working_day",
)

_CLES_SAISIE = (
    "name",
    "amount",
    "catalog_prime_id",
    "is_socially_taxed",
    "is_taxable",
    "payroll_quantity",
    "sur_le_net",
    "export_code",
    "quantity_kind",
    "situation_repas",
    "description",
    "participation_campaign_id",
    "participation_bulletin_id",
)


#: Clés de `specificites_paie` que seules la DSN (export et import) lisent :
#: les poser ou les corriger ne change aucun bulletin.
#: `jtc_atelier` n'est lu que par le calcul annuel des JTC (janvier) : aucun
#: bulletin ne le lit non plus. `historique_contrat` (renouvellements, passage en
#: CDI : 09/12/2026) n'est lu que par l'écran.
_SPECIFICITES_DSN_SEULE = frozenset(
    {
        "affiliations_psc",
        "dsn_reprise",
        "jtc_atelier",
        "historique_contrat",
        # Note jaune « Choix de la société » (26/12/2026) : lue par aucun calcul.
        "choix_societe",
    }
)
#: Brut du contrat payé avant la reprise (27/12/2026) : lu au seul bulletin de fin
#: de CDD ; le saisir ne met « À recalculer » que ce mois-là.
_BRUT_AVANT_REPRISE = "brut_contrat_avant_reprise"
#: Clés de la prévoyance de la fiche qu'aucun calcul ne lit (le moteur ne lit que
#: `adhesion` et `lignes_specifiques`) : la formule de société d'où viennent les lignes
#: (02/11/2026) et la marque « attribuée d'office » (04/12/2026, envoyée à faux par
#: chaque enregistrement de la fiche : sans l'exclure, les brouillons passaient
#: « À recalculer » à tort).
_CLES_PREVOYANCE_SANS_CALCUL = frozenset({"formule_id", "attribuee_d_office"})


def _extrait(source: Mapping[str, Any] | None, cles: Sequence[str]) -> dict[str, Any]:
    row = source or {}
    return {cle: row.get(cle) for cle in cles}


def _fiche(
    employee: Mapping[str, Any] | None, year: int | None = None, month: int | None = None
) -> dict[str, Any]:
    """La fiche hachée, sans les clés de `specificites_paie` propres à la DSN.

    Une fiche qui ne les porte pas est extraite telle quelle : son empreinte
    reste celle d'avant cette exclusion.

    La classification est celle qui vaut au dernier jour du mois : un changement
    daté (`convention_datee`) ne touche pas l'empreinte des mois d'avant sa date.
    Sans changement daté, elle est hachée telle quelle.
    """
    fiche = _extrait(employee, _CLES_FICHE)
    if year is not None and month is not None:
        # Horaire daté : la durée du mois et, seulement s'il y en a, les seuils
        # des semaines qui n'ont pas cette durée ; la liste des durées elle-même
        # n'est pas hachée (une fiche sans changement daté garde son empreinte).
        seuils = seuils_du_bulletin(fiche, year, month)
        du_mois = duree_du_mois_sur_la_fiche(fiche, year, month)
        fiche["duree_hebdomadaire"] = du_mois.get("duree_hebdomadaire")
        fiche["is_temps_partiel"] = du_mois.get("is_temps_partiel")
        if seuils:
            fiche["seuils_dates"] = {lundi.isoformat(): v for lundi, v in sorted(seuils.items())}
        fiche["classification_conventionnelle"] = classification_du_mois(
            fiche.get("classification_conventionnelle"), year, month
        )
    classification = fiche.get("classification_conventionnelle")
    if isinstance(classification, Mapping) and CLE_DUREES in classification:
        fiche["classification_conventionnelle"] = {
            cle: valeur for cle, valeur in classification.items() if cle != CLE_DUREES
        }
    specificites = fiche.get("specificites_paie")
    if isinstance(specificites, Mapping) and _SPECIFICITES_DSN_SEULE & specificites.keys():
        specificites = {
            cle: valeur
            for cle, valeur in specificites.items()
            if cle not in _SPECIFICITES_DSN_SEULE
        }
        fiche["specificites_paie"] = specificites
    if isinstance(specificites, Mapping) and _BRUT_AVANT_REPRISE in specificites:
        fin = str(fiche.get("contract_end_date") or "")[:7]
        dernier_mois = year is None or month is None or fin == f"{year:04d}-{month:02d}"
        if specificites[_BRUT_AVANT_REPRISE] is None or not dernier_mois:
            specificites = {c: v for c, v in specificites.items() if c != _BRUT_AVANT_REPRISE}
            fiche["specificites_paie"] = specificites
    prevoyance = specificites.get("prevoyance") if isinstance(specificites, Mapping) else None
    if isinstance(prevoyance, Mapping) and _CLES_PREVOYANCE_SANS_CALCUL & prevoyance.keys():
        fiche["specificites_paie"] = {
            **specificites,
            "prevoyance": {
                cle: valeur for cle, valeur in prevoyance.items() if cle not in _CLES_PREVOYANCE_SANS_CALCUL
            },
        }
    return fiche


def _iso_jour(entree: Mapping[str, Any], year: int, month: int) -> str | None:
    try:
        jour = int(entree["jour"])
        annee = int(entree.get("annee") or year)
        mois = int(entree.get("mois") or month)
        return date(annee, mois, jour).isoformat()
    except (KeyError, TypeError, ValueError):
        return None


def _liste_prevu(row: Mapping[str, Any] | None) -> list:
    bloc = (row or {}).get("planned_calendar") or {}
    if not isinstance(bloc, Mapping):
        return []
    jours = bloc.get("calendrier_prevu") or []
    return list(jours) if isinstance(jours, list) else []


def _liste_reel(row: Mapping[str, Any] | None) -> list:
    bloc = (row or {}).get("actual_hours") or {}
    if not isinstance(bloc, Mapping):
        return []
    jours = bloc.get("calendrier_reel") or []
    return list(jours) if isinstance(jours, list) else []


def _source_absence_par_date(absences: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    par_date: dict[str, str] = {}
    for row in absences:
        type_demande = str(row.get("type") or "")
        for jour in row.get("selected_days") or []:
            iso = str(jour)[:10]
            if par_date.get(iso) != "conge_paye":
                par_date[iso] = type_demande
    return par_date


def _avec_source_absence(
    prevu: list, absences: Iterable[Mapping[str, Any]], year: int, month: int
) -> list[dict[str, Any]]:
    source = _source_absence_par_date(absences)
    sorties: list[dict[str, Any]] = []
    for entree in prevu:
        if not isinstance(entree, Mapping):
            continue
        copie = dict(entree)
        # Bornes d'un congé parental : changer sa fin prévue réécrit les jours
        # déjà payés sans changer leur paie ; ils ne passent pas « à recalculer ».
        copie.pop("periode_absence", None)
        if copie.get("type") == "conges_payes":
            iso = _iso_jour(copie, year, month)
            if iso and iso in source:
                copie["source_absence"] = source[iso]
        sorties.append(copie)
    return sorties


def _absences_de_la_fenetre(
    absences: Iterable[Mapping[str, Any]], year: int, month: int
) -> list[dict[str, Any]]:
    premier, _, dernier = mois_de_la_fenetre(year, month)
    debut = date(premier[0], premier[1], 1).isoformat()
    fin = date(
        dernier[0], dernier[1], calendar.monthrange(dernier[0], dernier[1])[1]
    ).isoformat()
    retenues: list[dict[str, Any]] = []
    for row in absences:
        jours = [str(j)[:10] for j in (row.get("selected_days") or [])]
        if any(debut <= j <= fin for j in jours):
            retenues.append({"type": row.get("type"), "selected_days": jours})
    return retenues


def _calendriers_de_la_fenetre(
    calendriers: Mapping[tuple[int, int], Mapping[str, Any]],
    absences: Iterable[Mapping[str, Any]],
    year: int,
    month: int,
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for y, m in mois_de_la_fenetre(year, month):
        row = calendriers.get((y, m)) or {}
        out[f"{y:04d}-{m:02d}"] = {
            "prevu": _avec_source_absence(_liste_prevu(row), absences, y, m),
            # L'heure de début et de fin pointées, et la note de leur arrondi, ne
            # changent pas le bulletin (seulement les variables, qui ont leur
            # propre empreinte) : un réimport identique ne met rien « à recalculer ».
            "reel": [
                {k: v for k, v in e.items() if k not in ("debut", "fin", "arrondi")}
                for e in _liste_reel(row)
                if isinstance(e, Mapping)
            ],
        }
    return out


def _notes_du_mois(notes: Iterable[Mapping[str, Any]], year: int, month: int) -> list[dict[str, Any]]:
    prefixe = f"{year:04d}-{month:02d}"
    retenues: list[dict[str, Any]] = []
    for note in notes:
        jour = str(note.get("date") or "")[:10]
        if jour.startswith(prefixe):
            retenues.append({"type": note.get("type"), "amount": note.get("amount"), "date": jour})
    return retenues


def _fenetre_pour_empreinte(
    company: Mapping[str, Any] | None,
    year: int,
    month: int,
    fenetre_variables: Mapping[str, Any] | None = None,
    surcharges_fenetre: Mapping[tuple[int, int], date] | None = None,
) -> dict[str, str]:
    """Fenêtre réellement utilisée : celle du générateur, ou la même règle + surcharge."""
    if fenetre_variables and fenetre_variables.get("debut") and fenetre_variables.get("fin"):
        return {
            "debut": str(fenetre_variables["debut"])[:10],
            "fin": str(fenetre_variables["fin"])[:10],
        }
    from app.modules.payroll.application.periode_variables_service import (
        _bornes_regle,
        _mois_precedent,
    )
    from app.shared.domain.periode_variables import resoudre_fenetre

    societe = company or {}
    bornes = _bornes_regle(societe, year, month)
    annee_prec, mois_prec = _mois_precedent(year, month)
    surcharges = surcharges_fenetre or {}
    fin_precedente = surcharges.get((annee_prec, mois_prec))
    if fin_precedente is None:
        fin_precedente = _bornes_regle(societe, annee_prec, mois_prec)[1]
    fenetre = resoudre_fenetre(
        bornes_regle=bornes,
        fin_mois_precedent=fin_precedente,
        surcharge=surcharges.get((year, month)),
    )
    return {"debut": fenetre.debut.isoformat(), "fin": fenetre.fin.isoformat()}


def parametres_societe_pour_empreinte(
    company: Mapping[str, Any] | None, annee: int
) -> dict[str, Any]:
    societe = company or {}
    reglages = societe.get("settings") or {}
    if not isinstance(reglages, Mapping):
        reglages = {}
    # L'effectif par palier : seul un seuil franchi change le bulletin. Sa
    # saisie pour l'année compte aussi (elle retire l'alerte du bulletin).
    effectif = effectif_retenu(societe, annee)
    parametres = {
        "idcc": societe.get("idcc"),
        "effectif": palier_effectif(effectif.valeur),
        "effectif_saisi": effectif.saisi_pour_l_annee,
        "taux_at_mp": societe.get("taux_at_mp"),
        "taux_vm": societe.get("taux_vm"),
        "taux_fnal": societe.get("taux_fnal"),
        "paie_jour_de_fin": societe.get("paie_jour_de_fin"),
        "paie_occurrence": societe.get("paie_occurrence"),
        "paniers_non_soumis_dans_mns": reglages.get("paniers_non_soumis_dans_mns"),
        "jour_solidarite": reglages.get("jour_solidarite"),
        "date_paiement": reglages.get("date_paiement"),
        CLE_REGLAGE: reglages.get(CLE_REGLAGE) is True,
    }
    # Seulement s'il est réglé : une clé de plus pour tous périmerait tous les
    # bulletins déjà générés.
    if reglages.get("taux_assurance_chomage") is not None:
        parametres["taux_assurance_chomage"] = reglages.get("taux_assurance_chomage")
    # CP-MAINT : de même, le réglage ne compte que posé (« maintien chaque mois »).
    parametres.update(parametres_pour_empreinte(societe))
    parametres.update(parametres_de_retenue(societe))
    return parametres


def _porte_un_conge_paye(calendriers: Mapping[str, Any], year: int, month: int) -> bool:
    """Un jour de congés payés au planning du mois ou du mois d'avant (seuls lus
    par le calcul du mois : la fenêtre de paie peut commencer avant le 1er)."""
    avant, courant, _ = mois_de_la_fenetre(year, month)
    return any(
        jour.get("type") == "conges_payes"
        for y, m in (avant, courant)
        for liste in (calendriers.get(f"{y:04d}-{m:02d}") or {}).values()
        for jour in liste
    )


#: Types de jour retenus au taux d'absence (`calcul_brut.TYPES_RETENUS`), et le
#: férié : non payé avant 3 mois d'ancienneté, il se retient aussi au taux réglé.
#: Mieux vaut signaler un bulletin de trop qu'en laisser un faux sans signal.
_TYPES_RETENUS = ("absence_injustifiee", "absence_non_remuneree", "arret", "ferie")


def _porte_une_absence_retenue(calendriers: Mapping[str, Any], year: int, month: int) -> bool:
    """Une absence retenue (arrêt, sans solde, injustifiée, férié) au planning lu du mois."""
    avant, courant, _ = mois_de_la_fenetre(year, month)
    return any(
        str(jour.get("type") or "").startswith(_TYPES_RETENUS)
        for y, m in (avant, courant)
        for liste in (calendriers.get(f"{y:04d}-{m:02d}") or {}).values()
        for jour in liste
    )


def entrees_depuis_lectures(
    *,
    year: int,
    month: int,
    calendriers: Mapping[tuple[int, int], Mapping[str, Any]],
    absences: Iterable[Mapping[str, Any]],
    saisies: Iterable[Mapping[str, Any]],
    employee: Mapping[str, Any],
    company: Mapping[str, Any] | None,
    notes_de_frais: Iterable[Mapping[str, Any]] | None = None,
    fenetre_variables: Mapping[str, Any] | None = None,
    surcharges_fenetre: Mapping[tuple[int, int], date] | None = None,
) -> dict[str, Any]:
    """Pièces déjà lues → dictionnaire d'empreinte. Sans I/O."""
    absences_list = list(absences)
    calendriers_lus = _calendriers_de_la_fenetre(calendriers, absences_list, year, month)
    parametres = parametres_societe_pour_empreinte(company, year)
    # Congés au maintien : sans congé payé, le réglage ne change pas le bulletin ;
    # le poser ne doit pas bloquer la validation de tous les brouillons.
    if not _porte_un_conge_paye(calendriers_lus, year, month):
        parametres.pop(CLE_VALORISATION_CONGES, None)
    # Retenue réelle (D4) : de même, sans absence retenue elle ne change rien.
    if not _porte_une_absence_retenue(calendriers_lus, year, month):
        parametres.pop(CLE_METHODE_RETENUE, None)
    return construire_entrees(
        {
            "calendriers": calendriers_lus,
            "absences": _absences_de_la_fenetre(absences_list, year, month),
            "saisies": [_extrait(s, _CLES_SAISIE) for s in saisies],
            "fiche": _fiche(employee, year, month),
            "notes_de_frais": _notes_du_mois(notes_de_frais or [], year, month),
            "parametres_societe": parametres,
            "fenetre_variables": _fenetre_pour_empreinte(
                company, year, month, fenetre_variables, surcharges_fenetre
            ),
        }
    )


def empreinte_des_lectures(**kwargs: Any) -> str:
    return empreinte(entrees_depuis_lectures(**kwargs))


def poser_empreinte_depuis_lectures(payslip_data: Mapping[str, Any] | None, **kwargs: Any) -> dict[str, Any]:
    """Pose l'empreinte sur le JSON du bulletin, sans muter l'original."""
    return poser_empreinte(payslip_data, empreinte_des_lectures(**kwargs))


# --- Empreinte complémentaire : ce que le moteur lit pour le mois ----------------

#: Colonnes qui ne disent rien du calcul : identifiants, horodatages, rappels.
_COLONNES_HORS_CALCUL = frozenset(
    {
        "id",
        "company_id",
        "employee_id",
        "created_at",
        "updated_at",
        "created_by",
        "rtt_forfeited_by_user_id",
        "rtt_year_end_reminder_enabled",
        "rtt_year_end_reminder_days_before",
    }
)

#: Ce que le moteur lit d'une formule de mutuelle (engine/calcul_cotisations.py,
#: engine/calcul_net.py) : ni les codes DSN, ni l'organisme.
_CHAMPS_MUTUELLE = (
    "libelle",
    "montant_salarial",
    "montant_patronal",
    "part_patronale_soumise_a_csg",
    "part_salariale_deductible_impot",
    "part_salariale_obligatoire",
    "is_active",
)

#: Indemnités de départ : la date du calcul et les identifiants changent sans
#: que le montant bouge.
_CLES_INDEMNITES_HORS_CALCUL = frozenset({"calculation_date", "exit_id", "employee_id"})

_SORTIES_ANNULEES = frozenset({"cancelled", "canceled", "annule", "annulee"})


def _sans(row: Mapping[str, Any] | None, cles: frozenset[str] = _COLONNES_HORS_CALCUL) -> dict[str, Any] | None:
    if not isinstance(row, Mapping):
        return None
    return {k: v for k, v in row.items() if k not in cles}


def _cle_tri(valeur: Any) -> str:
    return json.dumps(valeur, sort_keys=True, ensure_ascii=False, default=str)


def _jour(valeur: Any) -> date | None:
    try:
        return date.fromisoformat(str(valeur)[:10])
    except (TypeError, ValueError):
        return None


def _specificites(employee: Mapping[str, Any]) -> dict[str, Any]:
    brut = employee.get("specificites_paie")
    if isinstance(brut, str):
        try:
            brut = json.loads(brut)
        except ValueError:
            return {}
    return brut if isinstance(brut, dict) else {}


def _mutuelle_du_mois(
    mutuelles: Iterable[Mapping[str, Any]], employee: Mapping[str, Any], year: int, month: int
) -> list[dict[str, Any]]:
    """Les formules que le bulletin du mois retient (surcharge du mois comprise)."""
    bloc = resolve_monthly_specificites(_specificites(employee), year, month).get("mutuelle")
    if not isinstance(bloc, Mapping) or not bloc.get("adhesion"):
        return []
    par_id = {str(m.get("id")): m for m in mutuelles}
    ids = sorted({str(i) for i in (bloc.get("mutuelle_type_ids") or []) if i})
    return [{"id": i, **_extrait(par_id.get(i), _CHAMPS_MUTUELLE)} for i in ids]


def _fractionnement_du_mois(
    droits: Iterable[Mapping[str, Any]], year: int, month: int
) -> list[dict[str, Any]]:
    """Les jours de fractionnement au solde du mois : ceux du 1er novembre passé.

    Rangés avec les ajustements de congés : sans jour validé, la partie ne change
    pas et aucun bulletin déjà calculé ne passe « À recalculer ».
    """
    return sorted(
        (
            dict(droit)
            for droit in droits
            if (int(droit.get("grant_year") or 0), 11) <= (year, month)
        ),
        key=_cle_tri,
    )


def _ajustements_du_mois(ajustements: Iterable[Mapping[str, Any]], year: int) -> list[dict[str, Any]]:
    """Les lignes jusqu'à l'année du bulletin, comme `get_applicable_adjustment`."""
    retenues = []
    for row in ajustements:
        try:
            annee = int(row.get("year") or 0)
        except (TypeError, ValueError):
            continue
        if annee <= year:
            ligne = _sans(row) or {}
            if "rtt_forfeited_at" in ligne:
                # La date de clôture ne change aucun calcul (les jours perdus,
                # si). Vidée plutôt qu'ôtée : ôtée, elle périmerait l'empreinte
                # de tous les bulletins déjà calculés.
                ligne["rtt_forfeited_at"] = None
                if row.get("rtt_forfeited_at") and not any(
                    valeur for cle, valeur in ligne.items() if cle != "year"
                ):
                    # Ligne vide, créée par la clôture d'un salarié qui n'en
                    # avait pas : comme si elle n'existait pas.
                    continue
            retenues.append(ligne)
    return sorted(retenues, key=_cle_tri)


def _bornes_du_mois(year: int, month: int, fenetre: Mapping[str, Any] | None) -> tuple[date, date]:
    """Mois civil ∪ fenêtre des variables : le départ et l'arrêt s'y rattachent."""
    debut = date(year, month, 1)
    fin = date(year, month, calendar.monthrange(year, month)[1])
    f_debut = _jour((fenetre or {}).get("debut"))
    f_fin = _jour((fenetre or {}).get("fin"))
    return (min(debut, f_debut) if f_debut else debut, max(fin, f_fin) if f_fin else fin)


def _depart_du_mois(
    sorties: Iterable[Mapping[str, Any]], bornes: tuple[date, date]
) -> list[dict[str, Any]]:
    """Le départ que le bulletin porte : type et indemnités (resolve_exit_state_for_payslip)."""
    retenues = []
    for row in sorties:
        if str(row.get("status") or "").lower() in _SORTIES_ANNULEES:
            continue
        dernier_jour = _jour(row.get("last_working_day"))
        if dernier_jour is None or not (bornes[0] <= dernier_jour <= bornes[1]):
            continue
        indemnites = row.get("calculated_indemnities")
        retenues.append(
            {
                "exit_type": row.get("exit_type"),
                "last_working_day": dernier_jour.isoformat(),
                "calculated_indemnities": _sans(indemnites, _CLES_INDEMNITES_HORS_CALCUL)
                if isinstance(indemnites, Mapping)
                else indemnites,
            }
        )
    return sorted(retenues, key=_cle_tri)


def _salaire_du_mois(historique: Iterable[Mapping[str, Any]], year: int, month: int) -> dict[str, Any]:
    """Les salaires datés jusqu'à la fin du mois (salaire du mois, prorata, rappel).

    Sans aucun, `salaire_actif_a_date` lit l'ancien salaire de la première
    entrée future : lui seul compte alors.
    """
    fin = date(year, month, calendar.monthrange(year, month)[1])
    lignes = [
        {
            "effective_date": jour.isoformat(),
            "ancien_salaire": row.get("ancien_salaire"),
            "nouveau_salaire": row.get("nouveau_salaire"),
        }
        for row in historique
        if (jour := _jour(row.get("effective_date"))) is not None
    ]
    lignes.sort(key=lambda l: (l["effective_date"], _cle_tri(l)))
    jusqu_au_mois = [l for l in lignes if l["effective_date"] <= fin.isoformat()]
    if jusqu_au_mois:
        return {"jusqu_au_mois": jusqu_au_mois}
    suivantes = [l for l in lignes if l["effective_date"] > fin.isoformat()]
    return {"ancien_salaire_suivant": suivantes[0]["ancien_salaire"] if suivantes else None}


def _arret_dans_le_mois(
    calendriers: Mapping[tuple[int, int], Mapping[str, Any]],
    year: int,
    month: int,
    bornes: tuple[date, date],
) -> bool:
    """Un jour d'arrêt typé : le moteur lit alors le réglage du maintien de salaire."""
    for y, m in mois_de_la_fenetre(year, month):
        for entree in _liste_prevu(calendriers.get((y, m))):
            if not isinstance(entree, Mapping) or not entree.get("arret_type"):
                continue
            iso = _iso_jour(entree, y, m)
            if iso and bornes[0].isoformat() <= iso <= bornes[1].isoformat():
                return True
    return False


#: Réglage du 23/10/2026 : il n'entre dans l'empreinte qu'allumé. La migration
#: le pose à false partout ; sans ce filtre, tous les bulletins avec un arrêt
#: passeraient « À recalculer ».
_CLE_DEDUIRE_IJSS = "deduire_ijss_sans_subrogation"
#: Réglage du 24/10/2026 : le barème de la convention n'y entre que choisi. La
#: migration ajoute la colonne, nulle partout ; sans ce filtre, tous les
#: bulletins avec un arrêt passeraient « À recalculer ».
_CLE_BAREME = "bareme_convention"


def _maintien_pour_empreinte(row: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Le réglage du maintien que le moteur lit : la déduction des IJSS seulement
    allumée, le barème seulement choisi."""
    reglage = _sans(row, _COLONNES_HORS_CALCUL | {_CLE_DEDUIRE_IJSS, _CLE_BAREME})
    if reglage is not None and row.get(_CLE_DEDUIRE_IJSS) is True:
        reglage[_CLE_DEDUIRE_IJSS] = True
    if reglage is not None and row.get(_CLE_BAREME):
        reglage[_CLE_BAREME] = row[_CLE_BAREME]
    return reglage


_CLE_REPOS_SENIORS = "repos_seniors_enabled"


def _conges_pour_empreinte(row: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Les réglages de congés que le moteur lit : la case « Repos seniors »
    seulement allumée. Sa colonne (23/11) ne fait pas passer « À recalculer »
    tous les bulletins des sociétés où elle reste éteinte."""
    reglage = _sans(row, _COLONNES_HORS_CALCUL | {_CLE_REPOS_SENIORS})
    if reglage is not None and row.get(_CLE_REPOS_SENIORS) is True:
        reglage[_CLE_REPOS_SENIORS] = True
    return reglage


def _reglages_societe_du_mois(
    complements: Complements,
    *,
    employee: Mapping[str, Any],
    company: Mapping[str, Any] | None,
    calendriers: Mapping[tuple[int, int], Mapping[str, Any]],
    year: int,
    month: int,
    bornes: tuple[date, date],
) -> dict[str, Any]:
    """Réglages société lus par le moteur hors de `parametres_societe_pour_empreinte`."""
    reglages = (company or {}).get("settings") or {}
    if not isinstance(reglages, Mapping):
        reglages = {}
    paie = reglages.get("parametres_paie")
    parties: dict[str, Any] = {
        "prime_anciennete": (paie.get("prime_anciennete") if isinstance(paie, Mapping) else None) or {},
    }
    if is_forfait_jour(employee.get("statut"), employee.get("is_forfait_jour")):
        parties["forfait_jours_ouvres_mois"] = reglages.get("forfait_jours_ouvres_mois")
    if _arret_dans_le_mois(calendriers, year, month, bornes):
        parties["maintien"] = _maintien_pour_empreinte(complements.maintien)
    jei = complements.jei
    if isinstance(jei, Mapping) and jei.get("jei_enabled"):
        parties["jei"] = _sans(jei)
    return parties


#: Ce que la paie lit des réglages du compteur d'heures. Le reste de la ligne
#: (semaines hautes et basses, lissage, dates de saisie) ne change aucun bulletin.
_CLES_REGLAGES_COMPTEUR = (
    "hs_routing_policy",
    "account_credit_source",
    "max_account_balance_hours",
    "hs_franchise_hours_per_period",
    "hs_franchise_period",
    "reference_period_months",
    "cycle_start_week_iso",
)


def reglages_du_compteur(row: Mapping[str, Any] | None, regle_du_salarie: str | None) -> dict[str, Any]:
    """Les réglages du compteur d'heures que le bulletin suit : ceux de la société
    et la règle propre du salarié. Compteur éteint : rien d'autre ne compte."""
    if not isinstance(row, Mapping) or row.get("hour_account_enabled") is not True:
        return {"compteur": False}
    return {"compteur": True, "regle_du_salarie": regle_du_salarie, **_extrait(row, _CLES_REGLAGES_COMPTEUR)}


#: Partie `arrets_anterieurs` : les arrêts d'avant le mois, ceux que la limite
#: annuelle du maintien légal additionne (D1226-4, `jours_legaux_des_12_mois`).
PARTIE_ARRETS_ANTERIEURS = "arrets_anterieurs"


def _arrets_anterieurs(
    absences: Iterable[Mapping[str, Any]] | None, bornes: tuple[date, date]
) -> list[dict[str, Any]]:
    """Les jours d'arrêt validés d'avant le mois, par demande (R-390).

    Lus sur `absence_requests` : les pièces déjà chargées pour l'empreinte, sans
    requête de plus. Un arrêt posé seulement au calendrier par l'import DSN (sans
    demande) n'y est pas ; il ne se modifie pas à l'écran.
    """
    limite = bornes[0].isoformat()
    arrets: list[dict[str, Any]] = []
    for row in absences or []:
        type_arret = str(row.get("type") or "")
        if not type_arret.startswith("arret"):
            continue
        jours = sorted(str(j)[:10] for j in (row.get("selected_days") or []) if str(j)[:10] < limite)
        if jours:
            arrets.append({"type": type_arret, "jours": jours})
    return sorted(arrets, key=_cle_tri)


#: Partie `activite_partielle` : le réglage de la société d'où le calendrier tire
#: la retenue et l'indemnité (`lignes_du_calendrier`). Hachées, ces deux lignes
#: n'existent pas en base : sans cette partie, un taux corrigé après le calcul ne
#: se verrait pas. Elle n'existe qu'un mois avec un jour d'activité partielle ;
#: partie à part, sans version : un bulletin calculé avant elle n'en a pas.
PARTIE_ACTIVITE_PARTIELLE = "activite_partielle"
_CLES_ACTIVITE_PARTIELLE_HORS_CALCUL = frozenset(
    {*_COLONNES_HORS_CALCUL, "updated_by", "reference_decision", "note"}
)


def _activite_partielle_dans_le_mois(
    calendriers: Mapping[tuple[int, int], Mapping[str, Any]],
    year: int,
    month: int,
    bornes: tuple[date, date],
) -> bool:
    """Un jour « Activité partielle » posé au calendrier dans les bornes du mois."""
    from app.modules.activite_partielle.domain.calendrier import TYPE_JOUR

    for y, m in mois_de_la_fenetre(year, month):
        for entree in _liste_prevu(calendriers.get((y, m))):
            if not isinstance(entree, Mapping) or str(entree.get("type") or "") != TYPE_JOUR:
                continue
            iso = _iso_jour(entree, y, m)
            if iso and bornes[0].isoformat() <= iso <= bornes[1].isoformat():
                return True
    return False


def complements_du_mois(
    complements: Complements,
    *,
    year: int,
    month: int,
    employee: Mapping[str, Any],
    company: Mapping[str, Any] | None,
    calendriers: Mapping[tuple[int, int], Mapping[str, Any]],
    fenetre: Mapping[str, Any] | None,
    absences: Iterable[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Les données de la liste complémentaire que le bulletin du mois lit. Sans I/O.

    La partie `arrets_anterieurs` n'existe qu'un mois avec un arrêt : seul lui
    dépend des arrêts passés. Partie à part, sans version à gérer : un bulletin
    calculé avant elle n'en a pas et `parties_changees` ne la compare pas.
    """
    bornes = _bornes_du_mois(year, month, fenetre)
    arrets = (
        {PARTIE_ARRETS_ANTERIEURS: _arrets_anterieurs(absences, bornes)}
        if absences is not None and _arret_dans_le_mois(calendriers, year, month, bornes)
        else {}
    )
    activite_partielle = (
        {
            PARTIE_ACTIVITE_PARTIELLE: _sans(
                complements.activite_partielle, _CLES_ACTIVITE_PARTIELLE_HORS_CALCUL
            )
        }
        if _activite_partielle_dans_le_mois(calendriers, year, month, bornes)
        else {}
    )
    return {
        **arrets,
        **activite_partielle,
        "mutuelle": _mutuelle_du_mois(complements.mutuelles, employee, year, month),
        "conges_ajustements": [
            *_ajustements_du_mois(complements.ajustements_conges, year),
            *_fractionnement_du_mois(complements.fractionnement, year, month),
        ],
        "conges_reglages": {
            "conges": _conges_pour_empreinte(complements.reglages_conges),
            "anciennete": _sans(complements.conges_anciennete),
        },
        "depart": _depart_du_mois(complements.sorties, bornes),
        PARTIE_SALAIRE: _salaire_du_mois(complements.historique_salaire, year, month),
        "reglages_societe": _reglages_societe_du_mois(
            complements,
            employee=employee,
            company=company,
            calendriers=calendriers,
            year=year,
            month=month,
            bornes=bornes,
        ),
        "adresse_societe": _adresse_societe(company, year),
        PARTIE_REGLAGES_COMPTEUR: reglages_du_compteur(
            complements.reglages_compteur, complements.regle_heures_sup
        ),
    }


def _adresse_societe(company: Mapping[str, Any] | None, year: int) -> dict[str, Any]:
    """Ce que le moteur lit de l'adresse de la société ([B8], 12/10/2026).

    Le code postal décide de la zone du barème du prélèvement à la source : on
    hache la zone, pas le code (déménager dans la même zone ne change rien). La
    ville décide du versement mobilité, dû à partir de 11 salariés ou quand
    l'effectif est inconnu (`baremes_loader.resoudre_taux_vm_pour_paie`).

    Partie à part, sans version à gérer : un bulletin calculé avant elle n'en a
    pas et `parties_changees` ne compare que les parties stockées des deux côtés.
    """
    societe = company or {}
    parties: dict[str, Any] = {"zone_pas": zone_du_code_postal(societe.get("adresse_code_postal"))}
    effectif = effectif_retenu(societe, year).valeur or 0
    if effectif <= 0 or effectif >= SEUIL_EFFECTIF_VERSEMENT_MOBILITE:
        parties["ville_versement_mobilite"] = str(societe.get("adresse_ville") or "").strip().upper()
    return parties


#: Le planning que le calcul du mois lit à coup sûr (lot 43) : le prévu du mois
#: civil et de la fenêtre des variables (arrêts, congés, fériés, horaire), le réel
#: de la fenêtre (heures, absences injustifiées) et les absences qui y touchent.
#: Ce qui change hors d'elle (le mois suivant posé, la semaine à cheval, les
#: pointages d'après la fenêtre) ne change que rarement le calcul : un brouillon
#: est alors recalculé au bac à sable avant de dire « À recalculer », comme un
#: validé (voir `_a_verifier`). Partie à part, sans version à gérer : un bulletin
#: calculé avant elle n'en a pas, et `parties_changees` ne la compare pas.
PARTIE_PLANNING_DU_MOIS = "planning_du_mois"

#: Les parties qu'un changement du planning d'à côté fait bouger.
_PARTIES_DU_PLANNING = frozenset({"calendriers", "absences"})


#: L'historique de salaire du mois (`_salaire_du_mois`).
PARTIE_SALAIRE = "salaire"


def planning_du_mois(entrees: Mapping[str, Any], year: int, month: int) -> dict[str, Any]:
    """La partie `planning_du_mois`, tirée des entrées canoniques de l'empreinte."""
    debut_mois = date(year, month, 1)
    fin_mois = date(year, month, calendar.monthrange(year, month)[1])
    fenetre = entrees.get("fenetre_variables") or {}
    f_debut = _jour(fenetre.get("debut")) or debut_mois
    f_fin = _jour(fenetre.get("fin")) or fin_mois
    debut, fin = min(debut_mois, f_debut).isoformat(), max(fin_mois, f_fin).isoformat()
    fenetre_debut, fenetre_fin = f_debut.isoformat(), f_fin.isoformat()
    prevu: list[Any] = []
    reel: list[Any] = []
    for cle in sorted(entrees.get("calendriers") or {}):
        bloc = (entrees.get("calendriers") or {}).get(cle) or {}
        try:
            annee, mois = int(str(cle)[:4]), int(str(cle)[5:7])
        except ValueError:
            continue
        for entree in bloc.get("prevu") or []:
            iso = _iso_jour(entree, annee, mois) if isinstance(entree, Mapping) else None
            if iso and debut <= iso <= fin:
                prevu.append(entree)
        for entree in bloc.get("reel") or []:
            iso = _iso_jour(entree, annee, mois) if isinstance(entree, Mapping) else None
            if iso and fenetre_debut <= iso <= fenetre_fin:
                reel.append(entree)
    absences = [
        absence
        for absence in entrees.get("absences") or []
        if any(debut <= str(jour)[:10] <= fin for jour in (absence.get("selected_days") or []))
    ]
    return {"prevu": prevu, "reel": reel, "absences": absences}


def empreintes_des_parties(
    entrees: Mapping[str, Any],
    complements: Mapping[str, Any] | None,
    *,
    mois: tuple[int, int] | None = None,
) -> dict[str, str]:
    """Un hash par partie : celles de l'empreinte d'entrée, puis les compléments,
    puis (le mois donné) le planning que le calcul du mois lit à coup sûr."""
    parties = dict(entrees)
    parties.update(complements or {})
    if mois is not None:
        parties[PARTIE_PLANNING_DU_MOIS] = planning_du_mois(entrees, *mois)
    return {nom: empreinte_partie(valeur) for nom, valeur in parties.items()}


def _complements_ou_none(
    complements: Complements | None,
    entrees: Mapping[str, Any],
    *,
    year: int,
    month: int,
    employee: Mapping[str, Any],
    company: Mapping[str, Any] | None,
    calendriers: Mapping[tuple[int, int], Mapping[str, Any]],
    absences: Iterable[Mapping[str, Any]] | None = None,
) -> dict[str, Any] | None:
    if complements is None:
        return None
    return complements_du_mois(
        complements,
        year=year,
        month=month,
        employee=employee,
        company=company,
        calendriers=calendriers,
        fenetre=entrees.get("fenetre_variables"),
        absences=absences,
    )


def poser_empreinte_complementaire_depuis_lectures(
    payslip_data: Mapping[str, Any] | None, **kwargs: Any
) -> dict[str, Any]:
    """À la génération : un hash par partie, posé sur le JSON du bulletin.

    Les parties d'entrée viennent des pièces déjà lues par le générateur (les
    mêmes que l'empreinte d'entrée) ; les compléments sont lus ici, après le
    calcul, par les mêmes lectures que la liste. Illisibles : seules les
    parties d'entrée sont posées — jamais un bulletin refusé pour elles.
    """
    entrees = entrees_depuis_lectures(**kwargs)
    try:
        complements: Complements | None = lire_complements(kwargs["employee"], kwargs.get("company"))
    except Exception:  # noqa: BLE001 — l'empreinte est une aide, pas une garde de calcul
        logger.warning("Compléments de l'empreinte illisibles à la génération", exc_info=True)
        complements = None
    du_mois = _complements_ou_none(
        complements,
        entrees,
        year=kwargs["year"],
        month=kwargs["month"],
        employee=kwargs["employee"],
        company=kwargs.get("company"),
        calendriers=kwargs["calendriers"],
        absences=kwargs.get("absences"),
    )
    return poser_empreinte_complementaire(
        payslip_data,
        empreintes_des_parties(entrees, du_mois, mois=(kwargs["year"], kwargs["month"])),
    )


def _entrees_depuis_cache(lectures: LecturesEmpreinte, year: int, month: int) -> dict[str, Any]:
    return entrees_depuis_lectures(
        year=year,
        month=month,
        calendriers=lectures.calendriers,
        absences=lectures.absences,
        saisies=lectures.saisies_par_mois.get((year, month), []),
        employee=lectures.employee,
        company=lectures.company,
        notes_de_frais=lectures.notes_de_frais,
        surcharges_fenetre=lectures.surcharges_fenetre,
    )


def empreinte_actuelle(employee_id: str, year: int, month: int) -> str | None:
    """Empreinte des lectures actuelles ; None si le salarié est illisible."""
    lectures = lire_lectures_salarie(employee_id, [(year, month)])
    if lectures is None:
        return None
    return empreinte(_entrees_depuis_cache(lectures, year, month))


def _cumuls_precedents_changes(
    lectures: LecturesEmpreinte, year: int, month: int, stockee: str | None
) -> bool | None:
    """Les cumuls du mois d'avant ont-ils changé depuis le calcul de ce bulletin ?

    false au premier mois d'un contrat : le bulletin repart de zéro, il ne dépend
    pas du mois d'avant (contrats successifs). None sans empreinte stockée.
    """
    if premier_mois_du_contrat(lectures.employee, year, month):
        return False
    if not stockee:
        return None
    precedent = mois_de_la_fenetre(year, month)[0]
    actuels = (lectures.calendriers.get(precedent) or {}).get("cumuls")
    return stockee != empreinte_cumuls(actuels)


@dataclass(frozen=True)
class EtatDuBulletin:
    """Un bulletin calculé face aux lectures actuelles."""

    empreinte_actuelle: str | None = None
    #: Calendrier, absences, saisies, fiche… changés depuis le calcul.
    entrees_changees: bool | None = None
    #: Ses cumuls de départ (ceux du mois d'avant) : changés, inchangés ou sans
    #: objet (premier mois du contrat), inconnus (bulletin d'avant l'empreinte).
    cumuls_precedents_changes: bool | None = None
    #: Le mois de la chaîne dont les cumuls de départ ont changé depuis son
    #: calcul : ce bulletin, ou un mois d'avant encore à recalculer. Corriger
    #: septembre en novembre laisse octobre périmé, donc novembre aussi.
    cascade_depuis: tuple[int, int] | None = None
    #: Les parties changées (mutuelle, fiche, planning…) quand le bulletin porte
    #: l'empreinte complémentaire ; None pour un bulletin d'avant elle.
    parties_changees: tuple[str, ...] | None = None
    #: Validé recalculé au bac à sable et différent : ce qui change (« le net à
    #: payer passerait de … à … »).
    ecart_au_bac_a_sable: str | None = None
    #: Validé aux entrées changées dont le recalcul au bac à sable tourne hors de
    #: la requête : ni « À recalculer » ni à jour tant que le verdict n'est pas là.
    verification_en_cours: bool = False
    #: Seuls le planning ou les absences hors du mois et de sa fenêtre ont changé
    #: (`planning_du_mois` identique), ou un salaire daté d'après le mois : un
    #: brouillon est vérifié au bac à sable.
    seulement_hors_du_mois: bool = False
    #: Ce que le bulletin a posé au compteur de modulation n'y est plus : à
    #: recalculer, même si ses montants sont justes (pas de bac à sable).
    mouvement_perdu: bool = False

    @property
    def a_recalculer(self) -> bool | None:
        if self.cascade_depuis is not None:
            return True
        return a_recalculer(self.entrees_changees, self.cumuls_precedents_changes)

    @property
    def raison_a_recalculer(self) -> str | None:
        """Ce qui a changé dans ses entrées, dit simplement (« La mutuelle a
        changé… ») ; le message général s'il ne sait pas quoi ; None sinon."""
        if self.entrees_changees is not True:
            return None
        message = message_a_recalculer(self.parties_changees)
        if self.ecart_au_bac_a_sable:
            return f"{message} {self.ecart_au_bac_a_sable}"
        return message

    def raison_du_badge(self, periode: tuple[int, int]) -> str | None:
        """Tout ce qui met le bulletin « À recalculer » : ses entrées, puis la
        chaîne des cumuls (le mois d'avant, ou le plus ancien à recalculer)."""
        raisons = [self.raison_a_recalculer] if self.raison_a_recalculer else []
        if self.cascade_depuis is not None:
            raisons.append(
                MESSAGE_A_REGENERER
                if self.cascade_depuis == periode
                else message_mois_d_avant_a_recalculer(*self.cascade_depuis)
            )
        return " ".join(raisons) or None


def _hash_ou_none(valeur: Any) -> str | None:
    return valeur if isinstance(valeur, str) and valeur else None


#: Ce qu'un bulletin validé ignore : la fiche et les réglages de paie de la
#: société sont ceux d'aujourd'hui, pas ceux du mois. Les réglages ne sont pas
#: datés (taux AT, effectif, journée de solidarité se saisissent en janvier pour
#: la nouvelle année) : les suivre périmerait tous les bulletins validés de
#: l'année close, et les recalculer leur appliquerait les valeurs de l'année
#: suivante. Seul le filtre change : le contenu haché reste le même.
_PARTIES_IGNOREES_SI_VALIDE = frozenset(
    {
        PARTIE_FICHE,
        "parametres_societe",
        "reglages_societe",
        "adresse_societe",
        PARTIE_ACTIVITE_PARTIELLE,
        PARTIE_REGLAGES_COMPTEUR,
    }
)


def du_contrat_range(ligne: Mapping[str, Any]) -> bool:
    """Le bulletin du contrat rangé d'un mois à deux contrats [D3]."""
    return bool(ligne.get("contract_period_id"))


def _avec_le_compteur(
    employee_id: str, lectures: LecturesEmpreinte | None, lignes: Iterable[Mapping[str, Any]]
) -> LecturesEmpreinte | None:
    """Les mouvements du compteur de modulation, lus une fois, et seulement si un
    bulletin en dépend. Illisibles : rien n'est dit sur le compteur."""
    if lectures is None or all(solde_lu(l.get("compteur_solde_avant")) is None for l in lignes):
        return lectures
    try:
        return replace(lectures, mouvements_compteur=lire_mouvements_du_compteur(employee_id))
    except Exception:  # noqa: BLE001 — un avertissement, jamais une garde de calcul
        logger.warning("Compteur de modulation illisible (%s)", employee_id, exc_info=True)
        return lectures


def _solde_du_compteur(
    lectures: LecturesEmpreinte, ligne: Mapping[str, Any], year: int, month: int
) -> float | None:
    """Le solde d'où partirait ce bulletin aujourd'hui ; None s'il n'a pas de
    compteur de modulation, ou si le compteur n'a pas pu être lu."""
    if lectures.mouvements_compteur is None or solde_lu(ligne.get("compteur_solde_avant")) is None:
        return None
    from app.modules.modulation.domain.compteur_reporte import solde_avant_la_paie_du_mois

    return solde_avant_la_paie_du_mois(lectures.mouvements_compteur, year, month)


def _compteur_change(
    lectures: LecturesEmpreinte, ligne: Mapping[str, Any], year: int, month: int
) -> bool:
    """Un mois d'avant refait, ou une correction à la main, a changé le compteur
    depuis le calcul : les heures payées ce mois-ci peuvent être fausses, sans
    qu'aucun planning, fiche ni cumul de ce bulletin n'ait bougé (27/12/2026)."""
    actuel = _solde_du_compteur(lectures, ligne, year, month)
    # Un validé vérifié au bac à sable avec un autre solde : c'est lui qui compte.
    garde = solde_lu(ligne.get("compteur_solde_verifie"))
    if garde is None:
        garde = solde_lu(ligne.get("compteur_solde_avant"))
    return actuel is not None and garde is not None and abs(actuel - garde) >= 0.005


def _complementaires_changees(
    ligne: Mapping[str, Any], periode: tuple[int, int], compteurs: Sequence[tuple[tuple[int, int], Any]]
) -> bool:
    """Temps partiel au compteur : un mois d'avant refait a payé plus ou moins
    d'heures à 10 %, ce qui reste à 10 % ce mois-ci n'est plus le même, alors que
    le solde du compteur, lui, n'a pas bougé (27/12/2026)."""
    from app.modules.modulation.domain.heures_complementaires import partage_change

    return partage_change(ligne.get(CLE_COMPTEUR_DU_BULLETIN), periode, compteurs)


def _mouvement_perdu(
    lectures: LecturesEmpreinte, ligne: Mapping[str, Any], year: int, month: int
) -> bool:
    """Les heures que ce bulletin a posées au compteur n'y sont plus telles quelles :
    un recalcul tombé en route les a défaites sans les remettre. Le mois suivant
    partirait d'un solde faux."""
    dites = variation_du_compteur(ligne)
    if lectures.mouvements_compteur is None or dites is None:
        return False
    from app.modules.modulation.domain.compteur_reporte import variation_posee_par_la_paie_du_mois

    posees = variation_posee_par_la_paie_du_mois(lectures.mouvements_compteur, year, month)
    return abs(posees - dites) >= 0.005


def _seul_un_salaire_d_apres_a_change(
    lectures: LecturesEmpreinte,
    annee: int,
    mois: int,
    stockees: Mapping[str, str],
    changees: Iterable[str],
) -> bool:
    """Sur la fiche et l'historique, rien n'a changé qu'un salaire daté d'après le mois.

    La fiche porte le salaire d'aujourd'hui : une augmentation au 01/12 ou au
    01/01 mettait « À recalculer » le brouillon d'octobre, qui paie pourtant le
    salaire d'octobre (LEWIS, 27/12/2026 ; toutes les augmentations de janvier
    feraient de même). On remet sur la fiche chaque salaire de l'historique : si
    l'un d'eux redonne l'empreinte du calcul, seul le salaire y a bougé. Le bac à
    sable tranche ensuite au centime.
    """
    touchees = set(changees) & {PARTIE_FICHE, PARTIE_SALAIRE}
    if not touchees or lectures.complements is None:
        return False
    fin = date(annee, mois, calendar.monthrange(annee, mois)[1])
    historique = lectures.complements.historique_salaire
    dates = [(jour, row) for row in historique if (jour := _jour(row.get("effective_date")))]
    apres = [row for jour, row in dates if jour > fin]
    if not apres:
        return False
    if PARTIE_SALAIRE in touchees:
        if len(apres) != len(dates):
            # Un salaire daté du mois ou d'avant : l'historique lu par ce mois ne
            # dépend pas des suivants, il a donc vraiment changé.
            return False
        d_avant = [None, *(row.get("ancien_salaire") for row in apres)]
        if stockees.get(PARTIE_SALAIRE) not in {
            empreinte_partie({"ancien_salaire_suivant": valeur}) for valeur in d_avant
        }:
            return False
    if PARTIE_FICHE in touchees:
        fiches = [dict(lectures.employee)]
        classification = lectures.employee.get("classification_conventionnelle")
        if isinstance(classification, Mapping):
            # Un nouvel horaire daté d'après le mois (12 h puis 4,8 h au 01/01) laisse
            # aussi sa trace pour la DSN, qu'aucun calcul ne lit : la fiche du calcul
            # l'avait déjà, ou pas encore.
            trace = classification.get(CLE_CHANGEMENT_TEMPS_TRAVAIL)
            jour = _jour(trace.get("date")) if isinstance(trace, Mapping) else None
            if jour is not None and jour > fin:
                sans_trace = {
                    cle: v for cle, v in classification.items() if cle != CLE_CHANGEMENT_TEMPS_TRAVAIL
                }
                fiches.append({**fiches[0], "classification_conventionnelle": sans_trace})
        salaires = [row.get(cle) for _, row in dates for cle in ("ancien_salaire", "nouveau_salaire")]
        # Mise en forme comprise (`construire_entrees`) : c'est elle qui est hachée.
        essais = (
            construire_entrees({"fiche": _fiche({**fiche, "salaire_de_base": valeur}, annee, mois)})
            for fiche in fiches
            for valeur in salaires
        )
        if not any(empreinte_partie(e["fiche"]) == stockees.get(PARTIE_FICHE) for e in essais):
            return False
    return True


def _etats_par_mois(
    lectures: LecturesEmpreinte | None, lignes: Iterable[Mapping[str, Any]]
) -> dict[tuple[int, int], EtatDuBulletin]:
    """L'état de chaque bulletin, mois après mois, la cascade suivant la chaîne.

    La cascade ne suit que les cumuls : un mois d'avant aux entrées changées
    (une fiche modifiée périme tous les brouillons du contrat) ne périme pas
    celui-ci tant qu'il n'a pas été recalculé. Elle s'arrête à un bulletin
    repris, à un mois sans bulletin et au premier mois d'un contrat.

    Un mois d'un ancien contrat n'est jamais signalé (il ne se recalcule
    plus) ; un bulletin validé ne l'est pas pour une fiche ou un réglage de
    paie de la société modifiés depuis.
    """
    etats: dict[tuple[int, int], EtatDuBulletin] = {}
    lignes = sorted(lignes, key=lambda l: (int(l["year"]), int(l["month"])))
    compteurs = [
        ((int(l["year"]), int(l["month"])), l.get(CLE_COMPTEUR_DU_BULLETIN))
        for l in lignes
        if not du_contrat_range(l) and l.get(CLE_COMPTEUR_DU_BULLETIN)
    ]
    for ligne in lignes:
        if du_contrat_range(ligne):
            # Le bulletin du contrat rangé d'un mois à deux contrats se recalcule
            # sur demande, sur la fiche rangée : l'état du mois est celui du
            # bulletin de la fiche, qu'il ne doit pas écraser [D3].
            continue
        periode = (int(ligne["year"]), int(ligne["month"]))
        if lectures is None or str(ligne.get("origine") or "calcule") == "importe":
            etats[periode] = EtatDuBulletin()
            continue
        annee, mois = periode
        if not mois_du_contrat_en_cours(lectures.employee, annee, mois):
            # Un ancien contrat : son bulletin ne se recalcule que sur demande
            # (sur la fiche rangée avec lui), rien à signaler.
            etats[periode] = EtatDuBulletin()
            continue
        #: Validé : une fiche ou un réglage de la société modifiés depuis (ils
        #: sont ceux d'aujourd'hui) ne le remettent pas en cause ; le reste, si.
        valide = str(ligne.get("status") or "") == "valide"
        try:
            entrees, parties = _parties_du_mois(lectures, annee, mois)
            actuelle = empreinte(entrees)
            propres = _cumuls_precedents_changes(
                lectures, annee, mois, _hash_ou_none(ligne.get("empreinte_cumuls_precedents"))
            )
        except (KeyError, TypeError, ValueError):
            etats[periode] = EtatDuBulletin()
            continue
        cascade = periode if propres else None
        if cascade is None and not premier_mois_du_contrat(lectures.employee, annee, mois):
            precedent = etats.get(mois_de_la_fenetre(annee, mois)[0])
            cascade = precedent.cascade_depuis if precedent else None
        stockees = empreinte_complementaire_valide(ligne.get("empreinte_complementaire"))
        hors_du_mois = False
        if stockees is not None:
            # Calculé avec l'empreinte complémentaire : elle seule décide, partie
            # par partie (elle contient celles de l'empreinte d'entrée).
            changees: tuple[str, ...] | None = parties_changees(stockees, parties)
            if valide:
                changees = tuple(p for p in changees if p not in _PARTIES_IGNOREES_SI_VALIDE)
            entrees_changees: bool | None = bool(changees)
            du_salaire = set(changees) & {PARTIE_FICHE, PARTIE_SALAIRE}
            du_reste = set(changees) - du_salaire
            hors_du_mois = (
                bool(changees)
                and (
                    not du_reste
                    or (
                        PARTIE_PLANNING_DU_MOIS in stockees
                        and PARTIE_PLANNING_DU_MOIS in parties
                        and du_reste <= _PARTIES_DU_PLANNING
                    )
                )
                and (
                    not du_salaire
                    or _seul_un_salaire_d_apres_a_change(lectures, annee, mois, stockees, changees)
                )
            )
        else:
            # Bulletin d'avant elle : l'empreinte d'entrée seule, comme avant.
            changees = None
            entrees_changees = etat_a_recalculer(
                _hash_ou_none(ligne.get("empreinte_entrees")), actuelle
            )
            if valide and entrees_changees:
                # Le hash global ne dit pas si c'est la fiche : on ne sait pas.
                entrees_changees = None
        perdu = _mouvement_perdu(lectures, ligne, annee, mois)
        if (
            perdu
            or _compteur_change(lectures, ligne, annee, mois)
            or _complementaires_changees(ligne, periode, compteurs)
        ):
            changees = (*(changees or ()), PARTIE_COMPTEUR)
            entrees_changees = True
            hors_du_mois = False
        etats[periode] = EtatDuBulletin(
            empreinte_actuelle=actuelle,
            entrees_changees=entrees_changees,
            cumuls_precedents_changes=propres,
            cascade_depuis=cascade,
            parties_changees=changees,
            seulement_hors_du_mois=hors_du_mois,
            mouvement_perdu=perdu,
        )
    return etats


def _parties_du_mois(
    lectures: LecturesEmpreinte, year: int, month: int
) -> tuple[dict[str, Any], dict[str, str]]:
    """Les entrées du mois (empreinte d'entrée) et un hash par partie."""
    entrees = _entrees_depuis_cache(lectures, year, month)
    du_mois = _complements_ou_none(
        lectures.complements,
        entrees,
        year=year,
        month=month,
        employee=lectures.employee,
        company=lectures.company,
        calendriers=lectures.calendriers,
        absences=lectures.absences,
    )
    return entrees, empreintes_des_parties(entrees, du_mois, mois=(year, month))


# --- Un validé dont l'empreinte change : recalculé d'abord au bac à sable ----------
#
# Choix du 12/10/2026 (rejeu final A et C2) : poser le calendrier du mois suivant
# faisait passer « À recalculer » un bulletin validé dont le calcul ne change pas
# (l'empreinte hache M-1, M et M+1 entiers). Avant de le dire, Martine le
# recalcule au bac à sable, en lecture seule (rien ne peut être écrit), et le
# compare au centime au bulletin enregistré.
#
# Le recalcul ne fait jamais attendre l'écran (environ 6 s par bulletin, mesure
# du 13/10) : il tourne hors de la requête. Pendant ce temps, le bulletin est
# « à vérifier » : ni « À recalculer » ni à jour. Le verdict, gardé par état :
# identique, le bulletin est à jour (la liste repose ses empreintes, hors de la
# requête) ; différent, « À recalculer » en disant ce qui change ; sans verdict
# (bac à sable en échec), la règle d'avant : « À recalculer ».
#
# Seules ses ENTRÉES changées sont vérifiées ainsi : un mois d'avant recalculé
# depuis (cumuls de départ changés, cascade) est la chaîne de paie, il reste « À
# recalculer ». Un même état n'est vérifié qu'une fois par processus.
#
# Lot 43 (rejeu final C3, 13/10) : un BROUILLON passait aussi « À recalculer »
# quand on posait le mois suivant. Il est vérifié de même, mais seulement quand
# le changement est hors du mois et de sa fenêtre (`planning_du_mois` identique,
# seuls le planning ou les absences d'à côté ont bougé). Un changement du mois
# lui-même — le cas courant, la gestionnaire corrige son mois — le rend « À
# recalculer » tout de suite, sans bac à sable. Pendant la vérification, sa
# validation attend le verdict (`raisons_de_ne_pas_valider`). Même règle pour une
# augmentation datée d'après le mois (`_seul_un_salaire_d_apres_a_change`, 27/12).


@dataclass(frozen=True)
class VerdictBacASable:
    """Le validé recalculé au bac à sable, face au bulletin enregistré."""

    identique: bool
    #: Ce qui change, s'il change.
    ecart: str | None = None


_VERDICTS: dict[str, VerdictBacASable | None] = {}
#: Les états dont la vérification est lancée et pas finie.
_EN_COURS: set[str] = set()
_VERROU_VERDICTS = threading.Lock()
#: Au-delà, la mémoire des verdicts repart de zéro (chaque état garde sa clé).
_VERDICTS_MAX = 2000
#: Deux recalculs à la fois au plus : une mutuelle modifiée peut changer
#: l'empreinte de tous les validés de l'année, ils attendent leur tour.
_EXECUTEUR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="bac-a-sable-valides")


def oublier_les_verdicts() -> None:
    """Vide la mémoire des verdicts (tests)."""
    with _VERROU_VERDICTS:
        _VERDICTS.clear()
        _EN_COURS.clear()


def _lancer_en_arriere_plan(tache: Callable[[], None]) -> None:
    """Hors de la requête (Cloud Run garde le processeur : `--no-cpu-throttling`)."""
    _EXECUTEUR.submit(tache)


def _cle_de_verdict(*morceaux: Any) -> str:
    texte = json.dumps(morceaux, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(texte.encode("utf-8")).hexdigest()


def _calculer_au_bac_a_sable(
    employee_id: str, year: int, month: int, cumuls_precedents: Any
) -> dict[str, Any]:
    from app.modules.payslips.infrastructure.providers import payslip_generator_provider

    return payslip_generator_provider.generate_en_bac_a_sable(
        employee_id, year, month, cumuls_precedents
    )


def verifier_valide_au_bac_a_sable(
    employee_id: str,
    year: int,
    month: int,
    *,
    cumuls_precedents: Any,
    cumuls_du_mois: Any,
) -> VerdictBacASable | None:
    """Recalcule le bulletin au bac à sable, en lecture seule, et le compare au
    centime à celui enregistré (montants et cumuls du mois). None si on ne peut
    pas savoir : bulletin illisible, bac à sable refusé ou en échec.

    Limite connue, laissée telle quelle (décision du 13/10) : le bac à sable ne
    régénère pas les variables automatiques de la société (la génération les
    écrit dans les saisies du mois) ; il relit celles enregistrées. Un validé
    dont seules ces variables changeraient passe donc pour identique.
    """
    from app.core.lecture_seule import lecture_seule

    try:
        enregistre = lire_bulletin_enregistre(employee_id, year, month)
        donnees = (enregistre or {}).get("payslip_data")
        if not isinstance(donnees, Mapping):
            return None
        with lecture_seule():
            resultat = _calculer_au_bac_a_sable(employee_id, year, month, cumuls_precedents)
        recalcule = (resultat or {}).get("payslip_data")
        if not isinstance(recalcule, Mapping):
            return None
        ecart = ecart_au_centime(
            donnees,
            recalcule,
            cumuls_stockes=cumuls_du_mois,
            cumuls_recalcules=(resultat or {}).get("cumuls"),
        )
    except Exception:  # noqa: BLE001 — sans verdict, la règle d'avant s'applique
        logger.warning(
            "Bulletin validé %s %02d/%s non recalculé au bac à sable",
            employee_id,
            month,
            year,
            exc_info=True,
        )
        return None
    return VerdictBacASable(identique=ecart is None, ecart=ecart)


def alerte_mois_passe_fiche_du_jour(
    payslip_data: Mapping[str, Any] | None,
    *,
    employee_id: str,
    year: int,
    month: int,
    aujourd_hui: date | None = None,
) -> dict[str, Any] | None:
    """Recalculer un mois passé relit la fiche et les réglages d'aujourd'hui (R-290).

    Seuls le salaire et les spécificités mensuelles sont datés. Dater la fiche
    entière serait un chantier : ici, le bulletin dit ce qui a changé depuis son
    dernier calcul, et rien quand rien n'a bougé ni pour le mois en cours.
    """
    aujourd_hui = aujourd_hui or date.today()
    if (year, month) >= (aujourd_hui.year, aujourd_hui.month):
        return None
    nouvelles = empreinte_complementaire_stockee(payslip_data)
    if not nouvelles:
        return None
    try:
        enregistre = lire_bulletin_enregistre(employee_id, year, month)
    except Exception:  # noqa: BLE001 — un avertissement, jamais une garde de calcul
        logger.warning("Bulletin précédent illisible pour l'alerte du mois passé", exc_info=True)
        return None
    stockees = empreinte_complementaire_stockee((enregistre or {}).get("payslip_data"))
    if not stockees:
        return None
    changees = [p for p in parties_changees(stockees, nouvelles) if p in _PARTIES_IGNOREES_SI_VALIDE]
    noms = noms_des_parties(changees)
    if not noms:
        return None
    liste = noms[0] if len(noms) == 1 else f"{', '.join(noms[:-1])} et {noms[-1]}"
    return {
        "code": "mois_passe_recalcule_fiche_du_jour",
        "severity": "warning",
        "critique": False,
        "message": (
            f"Bulletin de {month:02d}/{year} recalculé avec des valeurs d'aujourd'hui, "
            f"changées depuis son dernier calcul : {liste}. Martine ne sait pas de quand "
            "date le changement : vérifiez que ces valeurs s'appliquaient déjà ce mois-là."
        ),
    }


def _a_verifier(ligne: Mapping[str, Any], etat: EtatDuBulletin | None) -> bool:
    return (
        etat is not None
        and (str(ligne.get("status") or "") == "valide" or etat.seulement_hors_du_mois)
        and str(ligne.get("origine") or "calcule") != "importe"
        and etat.entrees_changees is True
        and etat.cascade_depuis is None
        and not etat.mouvement_perdu
    )


def _verifier_puis_garder(
    cle: str,
    employee_id: str,
    annee: int,
    mois: int,
    cumuls_precedents: Any,
    cumuls_du_mois: Any,
    ecriture: tuple[str, dict[str, Any], str | None, str] | None,
) -> None:
    """La vérification hors de la requête : le verdict, puis (identique, depuis la
    liste) les empreintes d'aujourd'hui reposées sur le bulletin."""
    try:
        verdict = verifier_valide_au_bac_a_sable(
            employee_id,
            annee,
            mois,
            cumuls_precedents=cumuls_precedents,
            cumuls_du_mois=cumuls_du_mois,
        )
        with _VERROU_VERDICTS:
            if len(_VERDICTS) >= _VERDICTS_MAX:
                _VERDICTS.clear()
            _VERDICTS[cle] = verdict
        if verdict is not None and verdict.identique and ecriture is not None:
            payslip_id, parametres, empreinte_lue, statut = ecriture
            try:
                poser_empreintes_verifiees(payslip_id, parametres, empreinte_lue, statut=statut)
            except Exception:  # noqa: BLE001 — le verdict reste juste, gardé en mémoire
                logger.warning("Empreintes du bulletin %s non reposées", payslip_id, exc_info=True)
    finally:
        with _VERROU_VERDICTS:
            _EN_COURS.discard(cle)


def _verifier_les_valides(
    employee_id: str,
    lignes: Iterable[Mapping[str, Any]],
    etats: dict[tuple[int, int], EtatDuBulletin],
    lectures: LecturesEmpreinte | None,
    *,
    seulement: tuple[int, int] | None = None,
    persister: bool = False,
) -> dict[tuple[int, int], EtatDuBulletin]:
    """Les validés aux entrées changées : le verdict du bac à sable s'il est connu,
    sinon « à vérifier » et la vérification lancée hors de la requête (voir plus
    haut). `persister` : la vérification repose les empreintes d'un identique."""
    if lectures is None:
        return etats
    from app.core.lecture_seule import ecritures_permises

    for ligne in lignes:
        if du_contrat_range(ligne):
            continue
        try:
            periode = (int(ligne["year"]), int(ligne["month"]))
        except (KeyError, TypeError, ValueError):
            continue
        if seulement is not None and periode != seulement:
            continue
        etat = etats.get(periode)
        if etat is None or not _a_verifier(ligne, etat):
            continue
        annee, mois = periode
        try:
            _entrees, actuelles = _parties_du_mois(lectures, annee, mois)
        except (KeyError, TypeError, ValueError):
            continue
        stockees = empreinte_complementaire_valide(ligne.get("empreinte_complementaire")) or {}
        cumuls_precedents = (lectures.calendriers.get(mois_de_la_fenetre(annee, mois)[0]) or {}).get(
            "cumuls"
        )
        cumuls_du_mois = (lectures.calendriers.get(periode) or {}).get("cumuls")
        solde_du_jour = _solde_du_compteur(lectures, ligne, annee, mois)
        cle = _cle_de_verdict(
            employee_id,
            periode,
            ligne.get("empreinte_entrees"),
            stockees,
            etat.empreinte_actuelle,
            actuelles,
            empreinte_cumuls(cumuls_precedents),
            empreinte_cumuls(cumuls_du_mois),
            solde_du_jour,
        )
        with _VERROU_VERDICTS:
            connu = cle in _VERDICTS
            verdict = _VERDICTS.get(cle)
            a_lancer = not connu and cle not in _EN_COURS
            if a_lancer:
                _EN_COURS.add(cle)
        if not connu:
            if a_lancer:
                ecriture = None
                if persister and ecritures_permises() and ligne.get("id"):
                    # Les parties qu'un validé ignore (fiche, réglages société)
                    # gardent leur empreinte d'origine : rien n'est dit sur elles.
                    # Un brouillon n'ignore rien : toutes sont celles d'aujourd'hui.
                    valide = str(ligne.get("status") or "") == "valide"
                    parties = {
                        **stockees,
                        **{
                            nom: valeur
                            for nom, valeur in actuelles.items()
                            if not (valide and nom in _PARTIES_IGNOREES_SI_VALIDE and nom in stockees)
                        },
                    }
                    ecriture = (
                        str(ligne["id"]),
                        {
                            "empreinte_entrees": etat.empreinte_actuelle,
                            "empreinte_complementaire": parties,
                            # Le solde d'avant du bulletin reste celui de son calcul ;
                            # celui de la vérification se garde à part.
                            **(
                                {CLE_COMPTEUR_VERIFIE: solde_du_jour}
                                if PARTIE_COMPTEUR in (etat.parties_changees or ())
                                else {}
                            ),
                        },
                        _hash_ou_none(ligne.get("empreinte_entrees")),
                        str(ligne.get("status") or ""),
                    )
                arguments = (cle, employee_id, annee, mois, cumuls_precedents, cumuls_du_mois, ecriture)
                try:
                    _lancer_en_arriere_plan(lambda arguments=arguments: _verifier_puis_garder(*arguments))
                except Exception:  # noqa: BLE001 — non lancée : la règle d'avant
                    logger.warning("Vérification du validé non lancée", exc_info=True)
                    with _VERROU_VERDICTS:
                        _EN_COURS.discard(cle)
                    continue
            # Une vérification déjà finie (lancée à côté, ou jouée sur place) donne
            # son verdict tout de suite ; sinon, « à vérifier ».
            with _VERROU_VERDICTS:
                connu = cle in _VERDICTS
                verdict = _VERDICTS.get(cle)
            if not connu:
                etats[periode] = replace(etat, entrees_changees=None, verification_en_cours=True)
                continue
        if verdict is None:
            continue
        if verdict.identique:
            etats[periode] = replace(etat, entrees_changees=False, parties_changees=())
        else:
            etats[periode] = replace(etat, ecart_au_bac_a_sable=verdict.ecart)
    return etats


#: Assez loin pour une correction tardive ; la chaîne s'arrête de toute façon
#: au premier mois repris ou sans bulletin.
MOIS_DE_CHAINE = 24


def etat_dans_la_chaine(employee_id: str, year: int, month: int) -> EtatDuBulletin | None:
    """L'état du bulletin de ce mois, cascade des mois d'avant comprise.

    Une lecture des empreintes des bulletins du salarié, une lecture groupée
    des entrées. None si le salarié ou ses bulletins sont illisibles.
    """
    borne = year * 12 + month
    lignes = [
        l
        for l in lire_empreintes_des_bulletins(employee_id)
        if borne - MOIS_DE_CHAINE <= int(l["year"]) * 12 + int(l["month"]) <= borne
    ]
    if not any((int(l["year"]), int(l["month"])) == (year, month) for l in lignes):
        return None
    periodes = sorted({(int(l["year"]), int(l["month"])) for l in lignes})
    lectures = lire_lectures_salarie(employee_id, periodes)
    if lectures is None:
        return None
    lectures = _avec_le_compteur(employee_id, lectures, lignes)
    etats = _etats_par_mois(lectures, lignes)
    # L'écran du bulletin, la validation, les exports : le verdict sans écriture
    # (reposer les empreintes changerait la date d'un bulletin peut-être ouvert,
    # et sa correction serait refusée pour conflit). La liste, elle, les repose.
    etats = _verifier_les_valides(employee_id, lignes, etats, lectures, seulement=(year, month))
    return etats.get((year, month))


def annoter_a_recalculer(employee_id: str, lignes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ajoute `a_recalculer` (true / false / null) à chaque ligne de la liste RH.

    Périmé quand ses entrées ont changé, ou quand un mois d'avant a été recalculé
    depuis (ses cumuls ne sont plus ceux du calcul, de proche en proche). Un
    bulletin repris ou d'un ancien contrat n'est pas recalculable : `null`,
    comme un bulletin d'avant ce changement (sans empreinte). Une seule
    lecture groupée pour tous les mois du salarié.
    """
    if not lignes:
        return lignes
    periodes = sorted({(int(l["year"]), int(l["month"])) for l in lignes})
    lectures = _avec_le_compteur(employee_id, lire_lectures_salarie(employee_id, periodes), lignes)
    try:
        etats = _etats_par_mois(lectures, lignes)
    except (KeyError, TypeError, ValueError):
        etats = {}
    etats = _verifier_les_valides(employee_id, lignes, etats, lectures, persister=True)
    annotées: list[dict[str, Any]] = []
    for ligne in lignes:
        copie = dict(ligne)
        copie.pop("empreinte_entrees", None)
        copie.pop("empreinte_cumuls_precedents", None)
        copie.pop("empreinte_complementaire", None)
        for cle in CLES_DU_COMPTEUR:
            copie.pop(cle, None)
        try:
            periode = (int(copie["year"]), int(copie["month"]))
            etat = None if du_contrat_range(copie) else etats.get(periode)
        except (KeyError, TypeError, ValueError):
            etat = None
        copie["a_recalculer"] = etat.a_recalculer if etat else None
        copie["a_verifier"] = bool(etat and etat.verification_en_cours)
        copie["raison_a_recalculer"] = etat.raison_du_badge(periode) if etat else None
        annotées.append(copie)
    return annotées
