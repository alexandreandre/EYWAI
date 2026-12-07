"""Commands compte d'heures modulation."""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

from app.modules.modulation.application.hour_account_queries import (
    mouvements_qui_font_le_compteur,
    sync_account_balance_cache,
    _movement_row_to_schema,
)
from app.modules.modulation.infrastructure import overtime_routing_repository as otr_repo
from app.modules.modulation.infrastructure import repository as repo
from app.modules.modulation.schemas.requests import ModulationMovementSchema

logger = logging.getLogger(__name__)


class SoldeInitialNonRemplace(RuntimeError):
    """Le solde repris n'a pas pu être remplacé ; le message dit ce qui en reste."""


#: Statuts d'un mouvement qui fait le solde (ceux que `marquer_remplaces` touche).
_ACTIFS = frozenset({"validated", "applied_payroll"})

_PREVENIR = (
    "Ouvrez le détail du compteur et prévenez le support avant de calculer un bulletin."
)


def _etat_en_base(nouveau_id: str, ids: list[str]) -> tuple[bool, set[str]] | None:
    """Relu en base : le nouveau solde fait-il le solde, et quelles anciennes
    lignes sont « remplacées » par lui. None si la base ne se relit pas."""
    try:
        lignes = repo.mouvements_par_ids([nouveau_id, *ids])
    except Exception:
        logger.exception("Solde initial : l'état du compteur n'a pas pu être relu")
        return None
    par_id = {str(ligne.get("id")): ligne for ligne in lignes}
    nouveau_actif = str((par_id.get(nouveau_id) or {}).get("status") or "") in _ACTIFS
    remplaces = {
        i
        for i in ids
        if str((par_id.get(i) or {}).get("status") or "") == "cancelled"
        and ((par_id.get(i) or {}).get("metadata") or {}).get("remplace_par") == nouveau_id
    }
    return nouveau_actif, remplaces


def _defaire_le_remplacement(
    nouveau: dict[str, Any],
    metadata: dict[str, Any],
    anciens: list[dict[str, Any]],
    marques: list[dict[str, Any]] | None,
) -> None:
    """Le remplacement n'est pas complet : le nouveau solde est annulé (gardé
    pour la trace) et les lignes passées « remplacées » reviennent. `marques`
    None : on ne sait pas lesquelles l'ont été ; toutes sont remises
    (`remettre_mouvements` ne touche qu'aux lignes « remplacées »).

    Puis l'état est relu en base, et le message dit ce qui y est vraiment :
    jamais de double compte ni de compteur trop bas silencieux. Lève, sauf si
    la base dit le remplacement fait en entier (le nouveau solde est gardé)."""
    from app.modules.modulation.domain.hour_account_rules import heures_en_texte

    nouveau_id = str(nouveau["id"])
    try:
        repo.annuler_mouvement(
            nouveau_id, {**metadata, "annule": "le solde repris n'a pas pu être remplacé"}
        )
    except Exception:
        logger.exception("Solde initial : le nouveau solde n'a pas pu être annulé")
    if marques is None:
        a_remettre = list(anciens)
    else:
        ids_marques = {str(m.get("id")) for m in marques}
        a_remettre = [m for m in anciens if str(m["id"]) in ids_marques]
    if a_remettre:
        try:
            repo.remettre_mouvements(a_remettre)
        except Exception:
            logger.exception("Solde initial : le solde repris n'a pas pu être remis")

    ids = sorted(str(m["id"]) for m in anciens)
    etat = _etat_en_base(nouveau_id, ids)
    if etat is None:
        raise SoldeInitialNonRemplace(
            "Le solde repris n'a peut-être pas été remplacé, et Martine n'a pas pu relire "
            "le compteur : il peut compter le nouveau solde en plus de l'ancien, ou être trop "
            f"bas. {_PREVENIR}"
        )
    nouveau_actif, remplaces = etat
    if nouveau_actif and remplaces == set(ids):
        logger.warning("Solde initial : remplacement fait malgré l'erreur, le nouveau solde est gardé")
        return
    if not nouveau_actif and not remplaces:
        raise SoldeInitialNonRemplace(
            "Le solde repris n'a pas pu être remplacé : rien n'a changé. Réessayez."
        )
    texte_nouveau = heures_en_texte(float(nouveau.get("hours") or 0))
    if nouveau_actif and not remplaces:
        raise SoldeInitialNonRemplace(
            "Le solde repris n'a pas pu être remplacé, et le nouveau solde "
            f"({texte_nouveau}) n'a pas pu être annulé : il est compté deux fois. {_PREVENIR}"
        )
    if nouveau_actif:
        raise SoldeInitialNonRemplace(
            f"Le solde repris n'a été remplacé qu'en partie : le nouveau solde ({texte_nouveau}) "
            f"est compté avec {len(ids) - len(remplaces)} ligne(s) de l'ancien sur {len(ids)} : "
            f"le compteur est trop haut. {_PREVENIR}"
        )
    raise SoldeInitialNonRemplace(
        "Le solde repris n'a pas pu être remplacé, et une partie est restée « remplacée » "
        f"({len(remplaces)} ligne(s) sur {len(ids)}) : le compteur est trop bas. {_PREVENIR}"
    )


def remplacer_solde_initial(
    company_id: str,
    employee_id: str,
    hours: float,
    *,
    year: int | None,
    note: str | None = None,
    validated_by: str | None = None,
) -> ModulationMovementSchema:
    """« Solde initial » : REMPLACE le solde repris de l'année choisie (lot
    SOLDES, appel du 03/12 : « on les corrige nous-mêmes »), il ne s'y ajoute
    plus.

    Le solde repris (solde initial de l'année, et tous les ajustements du
    script de reprise de Cartol de l'année, quel que soit leur mois) passe
    « remplacé » :
    hors du solde, gardé pour la trace, sa note et ses heures copiées dans le
    nouveau, qui prend le mois de la reprise. Rien n'est supprimé ; les autres
    mouvements restent. Sans solde repris, le nouveau vaut au début de l'année.
    Les compteurs (bulletin, compteur reporté, export, écran) le relisent :
    ils ne comptent que les mouvements actifs.

    Sans année, refusé (ValueError). Remplacement incomplet : défait, et
    `SoldeInitialNonRemplace` dit l'état laissé."""
    from app.modules.modulation.domain.hour_account_rules import (
        heures_en_texte,
        solde_repris_de,
    )

    if year is None:
        raise ValueError(
            "Choisissez l'année du solde initial : il remplace le solde repris de cette année-là."
        )
    annee = int(year)
    repris = solde_repris_de(repo.list_movements_for_employee(employee_id), annee)
    anciens = list(repris.mouvements) if repris else []
    note_libre = (note or "").strip() or None
    metadata: dict[str, Any] = {}
    if repris:
        metadata = {
            "solde_repris_avant": repris.heures,
            "remplace": [
                {
                    "id": str(m["id"]),
                    "movement_type": m.get("movement_type"),
                    "hours": float(m.get("hours") or 0),
                    "month": m.get("month"),
                    "note": m.get("note"),
                    "metadata": m.get("metadata") or {},
                }
                for m in anciens
            ],
        }
        note_libre = " ; ".join(
            x for x in (f"Remplace le solde repris ({heures_en_texte(repris.heures)})", note_libre) if x
        )
    row = repo.insert_movement(
        {
            "company_id": company_id,
            "employee_id": employee_id,
            "year": annee,
            "month": repris.mois if repris else None,
            "movement_type": "opening_balance",
            "hours": round(float(hours), 2),
            "status": "validated",
            "source": "manual_rh",
            "note": note_libre,
            "validated_by": validated_by,
            "metadata": metadata,
        }
    )
    if anciens:
        ids = sorted(str(m["id"]) for m in anciens)
        marques: list[dict[str, Any]] | None = []
        try:
            marques = repo.marquer_remplaces(ids, str(row["id"]))
            complet = sorted(str(m.get("id")) for m in marques) == ids
        except Exception:
            # La base a pu écrire avant l'erreur : elle seule dit ce qui est fait.
            logger.exception("Solde initial : le solde repris n'a peut-être pas passé « remplacé »")
            etat = _etat_en_base(str(row["id"]), ids)
            if etat is None:
                marques, complet = None, False
            else:
                nouveau_actif, remplaces = etat
                complet = nouveau_actif and remplaces == set(ids)
                marques = [m for m in anciens if str(m["id"]) in remplaces]
        if not complet:
            try:
                _defaire_le_remplacement(row, metadata, anciens, marques)
            finally:
                try:
                    sync_account_balance_cache(company_id, employee_id, annee)
                except Exception:
                    logger.exception("Solde initial : cache du compteur non recalé")
    sync_account_balance_cache(company_id, employee_id, annee)
    return _movement_row_to_schema(row)


def soldes_repris_du_salarie(employee_id: str) -> list[dict[str, Any]]:
    """Le solde repris de chaque année, pour l'écran « Solde initial »."""
    from app.modules.modulation.domain.hour_account_rules import soldes_repris

    return [
        {
            "year": s.annee,
            "month": s.mois,
            "hours": s.heures,
            "notes": [str(m["note"]) for m in s.mouvements if m.get("note")],
            # L'écran compte ce que « Solde initial » remplace, mois par mois.
            "movement_count": len(s.mouvements),
            "months": sorted(
                {m.get("month") for m in s.mouvements},
                key=lambda mois: -1 if mois is None else int(mois),
            ),
        }
        for s in soldes_repris(repo.list_movements_for_employee(employee_id))
    ]


def create_manual_adjustment(
    company_id: str,
    employee_id: str,
    hours: float,
    *,
    note: str | None = None,
    validated_by: str | None = None,
    year: int | None = None,
) -> ModulationMovementSchema:
    ref_year = year or date.today().year
    row = repo.insert_movement(
        {
            "company_id": company_id,
            "employee_id": employee_id,
            "year": ref_year,
            "month": date.today().month,
            "movement_type": "adjustment",
            "hours": round(float(hours), 2),
            "status": "validated",
            "source": "manual_rh",
            "note": note,
            "validated_by": validated_by,
        }
    )
    sync_account_balance_cache(company_id, employee_id, ref_year)
    return _movement_row_to_schema(row)


def create_credit_hs_movement(
    company_id: str,
    employee_id: str,
    year: int,
    month: int,
    hours: float,
    *,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return repo.insert_movement(
        {
            "company_id": company_id,
            "employee_id": employee_id,
            "year": year,
            "month": month,
            "movement_type": "credit_hs",
            "hours": round(float(hours), 2),
            "status": "validated",
            "source": "payroll_auto",
            "metadata": metadata or {},
        }
    )


def create_debit_recovery_movements(
    company_id: str,
    employee_id: str,
    par_mois: dict[tuple[int, int], dict[str, float]],
    *,
    reference_id: str,
    note: str | None = None,
) -> list[dict[str, Any]]:
    """Les débits d'une récupération, un par mois (chaque bulletin imprime ses
    prises et son solde), en un seul appel : tous ou aucun."""
    lignes = repo.insert_movements(
        [
            {
                "company_id": company_id,
                "employee_id": employee_id,
                "year": annee,
                "month": mois,
                "movement_type": "debit_recovery",
                "hours": round(sum(jours.values()), 2),
                "status": "validated",
                "source": "absence",
                "reference_id": reference_id,
                "note": note,
                # Les dates vont sur le bulletin (« 7 h le 13/07 », D3171-11).
                "metadata": {"jours": jours},
            }
            for (annee, mois), jours in sorted(par_mois.items())
        ]
    )
    for annee in sorted({a for a, _ in par_mois}):
        sync_account_balance_cache(company_id, employee_id, annee)
    return lignes


def annuler_debits_de_recuperation(request_id: str) -> int:
    """Une récupération annulée rend ses heures : ses débits passent à
    « annulé » (gardés pour la trace, hors du solde)."""
    lignes = repo.annuler_mouvements_de_reference(request_id, "debit_recovery")
    for ligne in lignes:
        sync_account_balance_cache(
            str(ligne["company_id"]), str(ligne["employee_id"]), int(ligne["year"])
        )
    return len(lignes)


def _exiger_un_bulletin_qui_porte_le_compteur(company_id: str, employee_id: str) -> None:
    """Sans cela, le geste serait enregistré et le bulletin n'en dirait rien : le
    compteur fermé ne s'imprime pas, le bulletin au forfait ne le lit pas."""
    if not repo.get_modulation_settings(company_id).hour_account_enabled:
        raise ValueError("Le compteur de récupération n'est pas ouvert pour cette société.")
    if repo.est_au_forfait_jours(employee_id):
        raise ValueError("Un salarié au forfait jours n'a pas de compteur de récupération.")


def payer_le_solde(
    company_id: str,
    employee_id: str,
    year: int,
    month: int,
    heures: float,
    *,
    par: str | None = None,
) -> dict[str, Any]:
    """Payer des heures du compteur sur le bulletin du mois (solde de janvier,
    départ…) : un débit « paiement » ; le bulletin du mois porte la prime."""
    from app.modules.modulation.domain.hour_account_rules import (
        heures_en_texte,
        solde_payable,
    )

    _exiger_un_bulletin_qui_porte_le_compteur(company_id, employee_id)
    heures = round(float(heures), 2)
    if heures <= 0:
        raise ValueError("Indiquez un nombre d'heures à payer.")
    solde = solde_payable(mouvements_qui_font_le_compteur(company_id, employee_id), year, month)
    if heures > solde:
        raise ValueError(
            f"Il n'y a que {heures_en_texte(solde)} à payer comme solde sur ce bulletin : les heures "
            "mises au compteur ce mois-ci se paient avec « Payer ces heures ce mois-ci »."
        )
    row = repo.insert_movement(
        {
            "company_id": company_id,
            "employee_id": employee_id,
            "year": year,
            "month": month,
            "movement_type": "debit_payout",
            "hours": heures,
            "status": "validated",
            "source": "manual_rh",
            "validated_by": par,
            "note": "Paiement du solde de récupération",
        }
    )
    sync_account_balance_cache(company_id, employee_id, year)
    return row


def annuler_paiement_du_mois(company_id: str, employee_id: str, year: int, month: int) -> int:
    """Les heures payées sur le bulletin du mois reviennent au compteur."""
    lignes = repo.annuler_paiements_du_mois(employee_id, year, month)
    if lignes:
        sync_account_balance_cache(company_id, employee_id, year)
    return len(lignes)


def choisir_le_mois(
    company_id: str,
    employee_id: str,
    year: int,
    month: int,
    *,
    choix: str,
    heures_sup: float,
    par: str | None = None,
) -> None:
    """Le choix du mois pour un salarié : « payer » ces heures, les mettre au
    « compteur », ou revenir à la « regle » de la société.

    La décision du mois l'emporte sur la règle ; sans décision, la règle joue."""
    if choix == "regle":
        otr_repo.supprimer_decision(employee_id, year, month)
        return
    _exiger_un_bulletin_qui_porte_le_compteur(company_id, employee_id)
    heures = round(max(0.0, float(heures_sup or 0)), 2)
    au_compteur = choix == "compteur"
    otr_repo.upsert_decision(
        {
            "company_id": company_id,
            "employee_id": employee_id,
            "year": year,
            "month": month,
            "total_hs_hours": heures,
            "hours_to_pay": 0 if au_compteur else heures,
            "hours_to_account": heures if au_compteur else 0,
            "status": "validated",
            "decided_by": par,
            "note": "Mises au compteur ce mois-ci" if au_compteur else "Payées ce mois-ci au lieu du compteur",
        }
    )
