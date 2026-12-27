"""Lecture de la rémunération brute de référence pour l'ICCP (règle du 1/10e)."""

from __future__ import annotations

import json
import math
from calendar import monthrange
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from app.modules.absences.domain.rules import get_cp_reference_period
from app.modules.payroll.engine.iccp_arbitrage import lire_parametres_conges
from app.modules.payroll.engine.motif_recours import prime_precarite_exclue_par_motif


def _safe_float(value: Any, default: float = 0.0) -> float:
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def get_cp_reference_period_bounds(
    ref_date: date, *, start_month: int = 6
) -> tuple[date, date]:
    return get_cp_reference_period(ref_date, start_month=start_month)


def _iter_months_in_period(period_start: date, period_end: date) -> list[tuple[int, int]]:
    months: list[tuple[int, int]] = []
    year, month = period_start.year, period_start.month
    while (year, month) <= (period_end.year, period_end.month):
        months.append((year, month))
        month += 1
        if month > 12:
            month = 1
            year += 1
    return months


def _format_periode(period_start: date, period_end: date) -> str:
    return (
        f"{period_start.strftime('%d/%m/%Y')} – {period_end.strftime('%d/%m/%Y')}"
    )


@dataclass
class ReferenceRemunerationResult:
    base_totale: float
    periode_debut: date
    periode_fin: date
    periode_label: str
    mois_avec_bulletin: int = 0
    mois_total: int = 0
    prime_precarite_incluse: float = 0.0
    alertes: list[str] = field(default_factory=list)
    source: str = "payslips"
    connue: bool = True


def lire_brut_payslip(payslip_data: dict | None) -> float:
    if not payslip_data:
        return 0.0
    return _safe_float(payslip_data.get("salaire_brut", 0))


def _jours_sous_contrat(annee: int, mois: int, depuis: date, jusqu_au: date) -> float:
    """Part du mois couverte par le contrat (jours calendaires)."""
    jours_du_mois = monthrange(annee, mois)[1]
    premier = max(depuis, date(annee, mois, 1))
    dernier = min(jusqu_au, date(annee, mois, jours_du_mois))
    return max(0, (dernier - premier).days + 1) / jours_du_mois


def _brut_du_bulletin(employee_id: str, annee: int, mois: int, supabase_client: Any) -> float | None:
    """Le brut du bulletin du mois (contrat de la fiche [D3]) ; None sans
    bulletin ; lève si la lecture échoue."""
    resp = (
        supabase_client.table("payslips")
        .select("payslip_data")
        .match({"employee_id": employee_id, "year": annee, "month": mois})
        .is_("contract_period_id", "null")  # le contrat de la fiche [D3]
        .maybe_single()
        .execute()
    )
    row = resp.data if resp and hasattr(resp, "data") else None
    if not row or not row.get("payslip_data"):
        return None
    return lire_brut_payslip(row["payslip_data"])


def bruts_du_contrat(
    employee_id: str,
    depuis: date,
    jusqu_au: date,
    supabase_client: Any,
    *,
    salaire: float,
    estimer_le_dernier_mois: bool,
) -> tuple[float, int, list[str]]:
    """La rémunération brute du contrat de `depuis` à `jusqu_au` inclus, pour
    l'estimation du dossier de départ : (total, mois lus sur un bulletin,
    alertes).

    Le dernier mois est estimé au salaire au prorata des jours sous contrat
    quand `estimer_le_dernier_mois` : c'est le mois de sortie, dont le bulletin
    porte déjà les indemnités de départ. Un mois sans bulletin vaut le salaire
    au prorata des jours sous contrat, et le dossier le dit ; une lecture qui
    échoue est dite illisible, pas absente. Rien avant `depuis`, rien après
    `jusqu_au` (L1242-16 : « pendant la durée de son contrat »)."""
    total = 0.0
    lus = 0
    alertes: list[str] = []
    mois_du_contrat = _iter_months_in_period(depuis, jusqu_au) if depuis <= jusqu_au else []
    for rang, (annee, mois) in enumerate(mois_du_contrat):
        part = _jours_sous_contrat(annee, mois, depuis, jusqu_au)
        if estimer_le_dernier_mois and rang == len(mois_du_contrat) - 1:
            if salaire > 0:
                total += salaire * part
            else:
                alertes.append(
                    f"Mois de sortie {mois:02d}/{annee} non estimé — salaire du contrat inconnu."
                )
            continue
        try:
            brut = _brut_du_bulletin(employee_id, annee, mois, supabase_client)
            etat = "absent"
        except Exception:
            import logging

            logging.getLogger(__name__).warning(
                "Bulletin %02d/%s illisible pour la rémunération du contrat",
                mois,
                annee,
                exc_info=True,
            )
            from app.modules.payroll.engine.replis import CODE_REPLI_REFERENCE_CONGES, noter_repli

            noter_repli(CODE_REPLI_REFERENCE_CONGES)
            brut, etat = None, "illisible"
        if brut is not None:
            total += brut
            lus += 1 if brut > 0 else 0
            continue
        if salaire > 0:
            total += salaire * part
            alertes.append(f"Bulletin {mois:02d}/{annee} {etat} — salaire du contrat utilisé.")
        else:
            alertes.append(f"Bulletin {mois:02d}/{annee} {etat} — mois ignoré.")
    return round(total, 2), lus, alertes


def lire_bruts_periode_reference(
    employee_id: str,
    ref_date: date,
    supabase_client: Any,
    *,
    start_month: int = 6,
    salaire_contractuel_fallback: float = 0.0,
    entree: date | None = None,
    sortie: date | None = None,
) -> ReferenceRemunerationResult:
    period_start, period_end = get_cp_reference_period_bounds(
        ref_date, start_month=start_month
    )
    if entree is not None or sortie is not None:
        # Le contrat borne la période : rien avant l'entrée, rien après la
        # sortie, le mois de sortie estimé au salaire (L3141-24 I, L1242-16).
        depuis = max(period_start, entree or period_start)
        jusqu_au = min(period_end, sortie or period_end)
        total, lus, alertes = bruts_du_contrat(
            employee_id,
            depuis,
            jusqu_au,
            supabase_client,
            salaire=salaire_contractuel_fallback,
            estimer_le_dernier_mois=sortie is not None and jusqu_au == sortie,
        )
        mois_total = len(_iter_months_in_period(depuis, jusqu_au)) if depuis <= jusqu_au else 0
        return ReferenceRemunerationResult(
            base_totale=total,
            periode_debut=depuis,
            periode_fin=jusqu_au,
            periode_label=_format_periode(depuis, jusqu_au),
            mois_avec_bulletin=lus,
            mois_total=mois_total,
            alertes=alertes,
            source="payslips",
        )
    months = _iter_months_in_period(period_start, period_end)
    total_brut = 0.0
    mois_avec_bulletin = 0
    alertes: list[str] = []

    for year, month in months:
        try:
            resp = (
                supabase_client.table("payslips")
                .select("payslip_data")
                .match({"employee_id": employee_id, "year": year, "month": month})
                .is_("contract_period_id", "null")  # le contrat de la fiche [D3]
                .maybe_single()
                .execute()
            )
            row = resp.data if resp and hasattr(resp, "data") else None
        except Exception:
            import logging

            logging.getLogger(__name__).warning(
                "Bulletin %02d/%s illisible pour le brut de référence des congés",
                month,
                year,
                exc_info=True,
            )
            row = None
            from app.modules.payroll.engine.replis import CODE_REPLI_REFERENCE_CONGES, noter_repli

            noter_repli(CODE_REPLI_REFERENCE_CONGES)

        if row and row.get("payslip_data"):
            brut = lire_brut_payslip(row["payslip_data"])
            if brut > 0:
                mois_avec_bulletin += 1
            total_brut += brut
        elif salaire_contractuel_fallback > 0:
            total_brut += salaire_contractuel_fallback
            alertes.append(
                f"Bulletin {month:02d}/{year} absent — salaire contractuel utilisé."
            )
        else:
            alertes.append(f"Bulletin {month:02d}/{year} absent — mois ignoré.")

    if mois_avec_bulletin == 0 and salaire_contractuel_fallback > 0:
        alertes.append(
            "Aucun bulletin sur la période de référence — estimation sur salaire contractuel."
        )

    return ReferenceRemunerationResult(
        base_totale=round(total_brut, 2),
        periode_debut=period_start,
        periode_fin=period_end,
        periode_label=_format_periode(period_start, period_end),
        mois_avec_bulletin=mois_avec_bulletin,
        mois_total=len(months),
        alertes=alertes,
        source="payslips",
    )


def lire_bruts_depuis_cumuls(
    employee_path: Path,
    period_start: date,
    period_end: date,
) -> ReferenceRemunerationResult:
    cumuls_dir = employee_path / "cumuls"
    total = 0.0
    mois_comptes = 0
    prev_brut_total: float | None = None

    for year, month in _iter_months_in_period(period_start, period_end):
        fichier = cumuls_dir / f"{month:02d}.json"
        if not fichier.exists():
            continue
        try:
            data = json.loads(fichier.read_text(encoding="utf-8"))
            brut_total = _safe_float(data.get("cumuls", {}).get("brut_total", 0))
        except (json.JSONDecodeError, OSError):
            continue
        if prev_brut_total is not None:
            delta = brut_total - prev_brut_total
            if delta > 0:
                total += delta
                mois_comptes += 1
        prev_brut_total = brut_total

    alertes: list[str] = []
    if mois_comptes == 0:
        alertes.append("Cumuls disque insuffisants pour la période de référence.")

    return ReferenceRemunerationResult(
        base_totale=round(total, 2),
        periode_debut=period_start,
        periode_fin=period_end,
        periode_label=_format_periode(period_start, period_end),
        mois_avec_bulletin=mois_comptes,
        mois_total=len(_iter_months_in_period(period_start, period_end)),
        alertes=alertes,
        source="cumuls",
    )


def lire_brut_total_contrat(
    employee_id: str,
    date_debut: date,
    date_fin: date,
    supabase_client: Any,
    *,
    salaire_contractuel_fallback: float = 0.0,
    estimer_le_mois_de_sortie: bool = False,
    brut_avant_reprise: float | None = None,
) -> tuple[float, list[str]]:
    """Somme des bruts du contrat (embauche → sortie) : `bruts_du_contrat`.

    Base de la prime de fin de contrat du dossier (L1243-8) : avec
    `estimer_le_mois_de_sortie`, le mois de sortie est estimé au salaire,
    jamais lu sur un bulletin qui porte déjà les indemnités de départ.

    Des mois sans bulletin (payés par l'ancien logiciel) : le cumul du mois
    d'avant la sortie les compte, plus `brut_avant_reprise` (fiche du salarié)
    pour les années d'avant. Même base que le bulletin de sortie ; sinon ces
    mois restent estimés au salaire."""
    total, lus, alertes = bruts_du_contrat(
        employee_id,
        date_debut,
        date_fin,
        supabase_client,
        salaire=salaire_contractuel_fallback,
        estimer_le_dernier_mois=estimer_le_mois_de_sortie,
    )
    if alertes and estimer_le_mois_de_sortie and salaire_contractuel_fallback > 0:
        par_les_cumuls = _brut_du_contrat_par_les_cumuls(
            employee_id, date_debut, date_fin, brut_avant_reprise, supabase_client
        )
        if par_les_cumuls is not None:
            sortie = salaire_contractuel_fallback * _jours_sous_contrat(
                date_fin.year, date_fin.month, date_debut, date_fin
            )
            return round(par_les_cumuls + sortie, 2), []
    # Seulement s'il y avait des bulletins à lire : le mois de sortie estimé
    # n'en est pas un.
    if lus == 0 and alertes and salaire_contractuel_fallback > 0:
        alertes.append("Aucun bulletin sur le contrat — estimation sur salaire contractuel.")
    return total, alertes


def cumul_avant_le_contrat(
    employee_id: str, debut_du_contrat: date, supabase_client: Any
) -> dict | None:
    """Le cumul `brut_total` laissé avant le premier mois du contrat de la fiche :
    `{brut_total_avant, brut_total_au_debut}`, ou None si les cumuls sont illisibles.

    `brut_total_avant` : le cumul du dernier mois de la même année avant le début
    du contrat (0 sans ligne) ; `brut_total_au_debut` : celui du premier mois du
    contrat (None sans ligne). Base de l'indemnité de fin de CDD : la
    rémunération du contrat est le cumul du mois d'avant le bulletin moins ce
    qu'un contrat précédent y a laissé (L1243-8) ; rien quand le compte est reparti
    de zéro avec le contrat, ou quand la reprise n'a repris que lui. On lit les cumuls, pas les
    bulletins : les mois repris suivent le cumul du cabinet, et un brouillon
    ancien peut ne plus y correspondre.
    """
    try:
        lignes = (
            supabase_client.table("employee_schedules")
            .select("month, cumuls")
            .eq("employee_id", employee_id)
            .eq("year", debut_du_contrat.year)
            .execute()
            .data
            or []
        )
    except Exception:  # noqa: BLE001 — le cumul seul reste, comme avant
        import logging

        logging.getLogger(__name__).warning(
            "Cumuls illisibles avant le contrat de %s", employee_id, exc_info=True
        )
        return None

    def _brut(ligne: dict) -> float:
        cumuls = (ligne.get("cumuls") or {}).get("cumuls") or {}
        return _safe_float(cumuls.get("brut_total", 0))

    avant = [l for l in lignes if int(l.get("month") or 0) < debut_du_contrat.month]
    au_debut = [l for l in lignes if int(l.get("month") or 0) == debut_du_contrat.month]
    dernier = max(avant, key=lambda l: int(l.get("month") or 0)) if avant else None
    laisse = round(_brut(dernier), 2) if dernier else 0.0
    premier = round(_brut(au_debut[0]), 2) if au_debut else None
    if laisse > 0 and (
        any(
            (reprise := _ouverture(l.get("cumuls"), debut_du_contrat.year)) is not None
            and reprise.ne_porte_que_le_contrat(debut_du_contrat)
            for l in lignes
        )
        or premier is not None
        and _compte_reparti_de_zero(employee_id, debut_du_contrat, laisse, premier, supabase_client)
    ):
        laisse = 0.0
    return {
        "debut": debut_du_contrat.isoformat(),
        "brut_total_avant": laisse,
        "brut_total_au_debut": premier,
    }


@dataclass(frozen=True)
class _Ouverture:
    """Le solde d'ouverture d'où part un cumul : le mois de bascule, et le premier
    mois qu'il compte (None quand il ne le dit pas : toute l'année civile)."""

    annee: int
    mois: int
    premier_mois: int | None

    def ne_porte_que_le_contrat(self, debut: date) -> bool:
        """L'ouverture posée pendant ce contrat ne compte aucun mois d'avant."""
        return (
            self.annee == debut.year
            and self.mois >= debut.month
            and self.premier_mois is not None
            and self.premier_mois >= debut.month
        )


def _ouverture(cumuls: Any, annee: int) -> _Ouverture | None:
    """L'ouverture dont part ce cumul ; Martine la garde dans les mois suivants
    du même contrat. None sans reprise."""
    reprise = (cumuls or {}).get("reprise")
    if not isinstance(reprise, dict) or not reprise:
        return None
    bascule = str(reprise.get("mois_de_bascule") or "")
    lu = len(bascule) >= 7 and bascule[:4].isdigit() and bascule[5:7].isdigit()
    mois = [int(m) for m in reprise.get("mois_repris") or [] if str(m).isdigit()]
    return _Ouverture(
        annee=int(bascule[:4]) if lu else annee,
        mois=int(bascule[5:7]) if lu else 12,
        premier_mois=min(mois) if mois else None,
    )


def _compte_reparti_de_zero(
    employee_id: str, debut: date, laisse: float, premier: float, supabase_client: Any
) -> bool:
    """Vrai si le cumul du premier mois du contrat ne porte que ce contrat :
    Martine repart de zéro à chaque contrat, l'ancien logiciel suit l'année
    civile. Le brut du bulletin de ce mois tranche, même s'il a un peu bougé."""
    try:
        du_mois = _brut_du_bulletin(employee_id, debut.year, debut.month, supabase_client)
    except Exception:  # noqa: BLE001 — sans bulletin lisible, la comparaison des cumuls reste
        return False
    return bool(du_mois) and abs(premier - du_mois) < abs(premier - laisse - du_mois)


def base_precarite_du_bulletin(
    employee_data: dict,
    annee: int,
    mois: int,
    supabase_client: Any,
    *,
    contrat_range: bool = False,
) -> dict | None:
    """`cumul_avant_le_contrat` pour le bulletin du dernier mois d'un CDD (le
    contrat de la fiche finit ce mois-ci), None sinon. `compte_depuis` : pour un
    contrat commencé une année d'avant, le jour depuis lequel il est compté.
    `contrat_range` : bulletin d'un contrat rangé [D3]."""
    type_contrat = str(employee_data.get("contract_type") or "").lower()
    if "cdd" not in type_contrat or "cdi" in type_contrat:
        return None

    def _jour(valeur: Any) -> date | None:
        try:
            return date.fromisoformat(str(valeur or "")[:10])
        except ValueError:
            return None

    fin = _jour(employee_data.get("contract_end_date"))
    debut = _jour(employee_data.get("hire_date"))
    if fin is None or debut is None or (fin.year, fin.month) != (annee, mois):
        return None
    employee_id = employee_data.get("id")
    if not employee_id:
        return None
    if contrat_range:
        # Son bulletin garde le cumul de son contrat : rien à retirer.
        base = {"debut": debut.isoformat(), "brut_total_avant": 0.0, "brut_total_au_debut": None}
    else:
        base = cumul_avant_le_contrat(str(employee_id), debut, supabase_client)
    if base is not None and debut.year < annee:
        cumuls = _cumuls_enregistres(str(employee_id), debut.year, annee, supabase_client)
        base["compte_depuis"] = _debut_du_compte(cumuls, debut, (annee, mois)).isoformat()
    return base


@dataclass(frozen=True)
class _CumulDuMois:
    brut_total: float
    ouverture: _Ouverture | None


def _cumuls_enregistres(
    employee_id: str, de: int, a: int, supabase_client: Any
) -> dict[tuple[int, int], _CumulDuMois]:
    """Le cumul `brut_total` de chaque mois enregistré, de l'année `de` à l'année
    `a` ; vide si la lecture échoue (le bulletin demande alors de vérifier)."""
    try:
        lignes = (
            supabase_client.table("employee_schedules")
            .select("year, month, cumuls")
            .eq("employee_id", employee_id)
            .gte("year", de)
            .lte("year", a)
            .execute()
            .data
            or []
        )
    except Exception:  # noqa: BLE001 — dans le doute, le bulletin demande de vérifier
        import logging

        logging.getLogger(__name__).warning(
            "Cumuls illisibles depuis le début du contrat de %s", employee_id, exc_info=True
        )
        return {}
    return {
        (int(l["year"]), int(l["month"])): _CumulDuMois(
            _safe_float(cumuls["brut_total"]), _ouverture(l["cumuls"], int(l["year"]))
        )
        for l in lignes
        if (cumuls := (l.get("cumuls") or {}).get("cumuls") or {}).get("brut_total") is not None
    }


def _debut_du_compte(
    cumuls: dict[tuple[int, int], _CumulDuMois], debut: date, bulletin: tuple[int, int]
) -> date:
    """Le jour depuis lequel le cumul du mois d'avant le bulletin compte le
    contrat ; `debut` s'il le compte en entier.

    Le cumul repris de l'ancien logiciel est posé au seul mois de bascule : il
    compte tout ce qui a été payé cette année-là, même avant ce mois. Un cumul
    calculé par Martine sans ouverture ne compte que depuis son premier mois. Le
    compte ne passe un 1er janvier que si décembre est connu et que janvier ne
    repart pas de zéro."""
    annee = debut.year
    for an in range(bulletin[0], debut.year, -1):
        if (an, 1) == bulletin:
            # Bulletin de janvier : il part du dernier cumul de l'année d'avant,
            # même si décembre n'est pas encore calculé.
            if not any(a == an - 1 for a, _ in cumuls):
                return date(an, 1, 1)
            continue
        decembre, janvier = cumuls.get((an - 1, 12)), cumuls.get((an, 1))
        if decembre is None or janvier is None or janvier.brut_total < decembre.brut_total:
            annee = an
            break
    plus_tot = max(debut, date(annee, 1, 1))
    de_l_annee = {
        m: c for (a, m), c in cumuls.items() if a == annee and plus_tot.month <= m and (a, m) < bulletin
    }
    if not de_l_annee or any(
        c.ouverture is not None and c.ouverture.annee == annee for c in de_l_annee.values()
    ):
        return plus_tot
    return max(plus_tot, date(annee, min(de_l_annee), 1))


def brut_saisi_avant_la_reprise(specificites: dict | None) -> float | None:
    """Le brut du contrat payé les années d'avant par l'ancien logiciel, saisi
    sur la fiche (`brut_contrat_avant_reprise`) ; None si rien n'est saisi."""
    try:
        montant = float((specificites or {}).get("brut_contrat_avant_reprise"))
    except (TypeError, ValueError):
        return None
    return montant if math.isfinite(montant) and montant >= 0 else None


def brut_du_contrat_dans_le_cumul(brut_total: float, lu: dict | None) -> float:
    """Le cumul du mois d'avant le bulletin, moins ce qu'un contrat précédent y a
    laissé (`cumul_avant_le_contrat`)."""
    deja = _safe_float((lu or {}).get("brut_total_avant"))
    au_debut = (lu or {}).get("brut_total_au_debut")
    # Un cumul du premier mois plus petit que celui d'avant : le compte est
    # reparti de zéro avec le contrat, rien à retirer.
    repart_de_zero = au_debut is not None and float(au_debut) < deja
    return max(0.0, brut_total - deja) if deja > 0 and not repart_de_zero else brut_total


def _brut_du_contrat_par_les_cumuls(
    employee_id: str, debut: date, sortie: date, saisi: float | None, supabase_client: Any
) -> float | None:
    """La rémunération du contrat jusqu'au mois d'avant la sortie, comme la compte
    le bulletin de sortie ; None s'il manque un cumul ou les années d'avant."""
    bulletin = (sortie.year, sortie.month)
    avant = (sortie.year - 1, 12) if sortie.month == 1 else (sortie.year, sortie.month - 1)
    entree = (debut.year, debut.month)
    if entree >= bulletin:
        return None
    cumuls = _cumuls_enregistres(employee_id, debut.year, sortie.year, supabase_client)
    dernier = cumuls.get(avant)
    # Un seul mois avant la sortie, sans bulletin : hors ouverture, son cumul est
    # encore celui du contrat d'avant (réembauche dans le même mois).
    if dernier is None or (
        avant == entree
        and not (dernier.ouverture and dernier.ouverture.ne_porte_que_le_contrat(debut))
    ):
        return None
    lu = cumul_avant_le_contrat(employee_id, debut, supabase_client)
    if lu is None:
        return None
    total = brut_du_contrat_dans_le_cumul(dernier.brut_total, lu)
    if _debut_du_compte(cumuls, debut, bulletin) > debut:
        if saisi is None:
            return None
        total += saisi
    return total


def estimer_extras_fin_contrat(
    brut_total_contrat: float,
    baremes: dict | None,
    *,
    is_cdd: bool = False,
    is_interim: bool = False,
    specificites: dict | None = None,
    classification: dict | None = None,
) -> tuple[float, float]:
    """Estime prime de précarité (CDD) et IFM (intérim), aligné sur calcul_brut.

    Le motif de recours qui exclut l'indemnité de fin de contrat (Code du
    travail, art. L1243-10, 1° ; voir engine/motif_recours.py) l'exclut ici aussi.
    """
    if brut_total_contrat <= 0:
        return 0.0, 0.0

    spec = specificites or {}
    baremes = baremes or {}
    montant_precarite = 0.0
    montant_ifm = 0.0

    if (
        is_cdd
        and not spec.get("exclure_prime_precarite")
        and not spec.get("cdd_sans_precarite")
        and not prime_precarite_exclue_par_motif(classification, spec)
    ):
        prec_cfg = (baremes.get("cdd", {}) or {}).get("precarite", {}) or {}
        if prec_cfg.get("actif") is not False:
            taux = float(prec_cfg.get("taux", 0.10))
            montant_precarite = round(brut_total_contrat * taux, 2)

    if is_interim and not spec.get("exclure_ifm"):
        ifm_cfg = (baremes.get("interim", {}) or {}).get("ifm", {}) or {}
        if ifm_cfg.get("actif") is not False:
            taux = float(ifm_cfg.get("taux", 0.10))
            montant_ifm = round(brut_total_contrat * taux, 2)

    return montant_precarite, montant_ifm


def ajouter_prime_precarite_si_cdd(
    base: float,
    *,
    is_cdd: bool,
    montant_precarite: float = 0.0,
    montant_ifm: float = 0.0,
) -> tuple[float, float]:
    extra = 0.0
    if is_cdd and montant_precarite > 0:
        extra += montant_precarite
    if montant_ifm > 0:
        extra += montant_ifm
    return round(base + extra, 2), round(extra, 2)


def calculer_base_reference_dixieme(
    employee_id: str,
    ref_date: date,
    supabase_client: Any,
    *,
    start_month: int = 6,
    salaire_contractuel_fallback: float = 0.0,
    employee_path: Path | None = None,
    is_cdd: bool = False,
    montant_precarite: float = 0.0,
    montant_ifm: float = 0.0,
    entree: date | None = None,
    sortie: date | None = None,
    sur_contrat: bool = False,
) -> ReferenceRemunerationResult:
    from datetime import timedelta
    from app.modules.payroll.infrastructure.reference_dixieme import base_de_reference

    debut, fin_theorique = get_cp_reference_period_bounds(ref_date, start_month=start_month)
    debut = entree if sur_contrat and entree else max(debut, entree) if entree else debut
    fin = min(ref_date, sortie or ref_date, fin_theorique)
    # Le dossier ne lit pas l'ICCP déjà payée dans son propre mois de sortie.
    # Le mois de sortie seul est explicitement estimé au salaire connu ; jamais
    # les mois passés absents, ni les mois futurs de la période de référence.
    avant = fin.replace(day=1) - timedelta(days=1) if sortie else fin
    resultat = base_de_reference(supabase_client, employee_id, debut, avant, entree=entree)
    alertes = list(resultat.alertes)
    base = resultat.base
    if sortie and base is not None:
        if salaire_contractuel_fallback > 0:
            base += salaire_contractuel_fallback * _jours_sous_contrat(fin.year, fin.month, debut, fin)
            alertes.append("Mois de sortie estimé au salaire du contrat ; mois passés lus sans estimation.")
        else:
            base = None
            alertes.append("Salaire du mois de sortie inconnu : comparaison au dixième impossible.")
    if base is None:
        alertes.append("Rémunération de la période de référence inconnue : maintien seul, vérifier le dixième.")
    base_avec_extras, extras = ajouter_prime_precarite_si_cdd(
        base or 0.0, is_cdd=is_cdd,
        montant_precarite=montant_precarite if base is not None else 0.0,
        montant_ifm=montant_ifm if base is not None else 0.0,
    )
    return ReferenceRemunerationResult(
        base_totale=base_avec_extras, periode_debut=debut, periode_fin=fin,
        periode_label=_format_periode(debut, fin), prime_precarite_incluse=extras,
        alertes=alertes, source="payslips" if base is not None else "inconnue",
        connue=base is not None,
    )


def calculer_iccp_l1243_8(
    brut_total_contrat: float,
    *,
    montant_precarite: float = 0.0,
    montant_ifm: float = 0.0,
    taux: float = 0.10,
) -> float:
    base = brut_total_contrat + max(montant_precarite, 0.0) + max(montant_ifm, 0.0)
    return round(base * taux, 2) if base > 0 else 0.0


def mettre_a_jour_brut_reference_cumul(
    cumuls_data: dict,
    brut_mois: float,
    ref_date: date,
    *,
    start_month: int = 6,
) -> dict:
    """Met à jour brut_reference_n_1 (somme des bruts de la période CP en cours)."""
    period_start, period_end = get_cp_reference_period_bounds(
        ref_date, start_month=start_month
    )
    cumuls = cumuls_data.setdefault("cumuls", {})
    stored_start = cumuls.get("brut_reference_period_start")
    stored_end = cumuls.get("brut_reference_period_end")

    if (
        stored_start != period_start.isoformat()
        or stored_end != period_end.isoformat()
    ):
        cumuls["brut_reference_n_1"] = round(brut_mois, 2)
        cumuls["brut_reference_period_start"] = period_start.isoformat()
        cumuls["brut_reference_period_end"] = period_end.isoformat()
    else:
        cumuls["brut_reference_n_1"] = round(
            float(cumuls.get("brut_reference_n_1", 0.0)) + brut_mois, 2
        )

    return cumuls_data


def lire_brut_reference_depuis_cumuls(cumuls_data: dict | None) -> float:
    if not isinstance(cumuls_data, dict):
        return 0.0
    nested = cumuls_data.get("cumuls", cumuls_data)
    if not isinstance(nested, dict):
        return 0.0
    return _safe_float(nested.get("brut_reference_n_1", 0.0))


def lire_parametres_depuis_baremes(baremes: dict | None) -> dict[str, float]:
    return lire_parametres_conges(baremes)
