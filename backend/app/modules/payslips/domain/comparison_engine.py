"""
Moteur de comparaison N vs N-1 sur payslip_data (pur domaine, sans I/O).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, List, Literal, Optional

from app.modules.payroll.engine.frais_professionnels import frais_du_bulletin
from app.shared.domain.pluriel import accord, pluriel

_NOMS_DES_MOIS = (
    "janvier", "février", "mars", "avril", "mai", "juin",
    "juillet", "août", "septembre", "octobre", "novembre", "décembre",
)


def _mois_en_clair(month: Any, year: Any, year_n: int) -> str | None:
    """« septembre », ou « décembre 2025 » quand l'année n'est pas celle de N."""
    try:
        m, a = int(month), int(year)
    except (TypeError, ValueError):
        return None
    if not 1 <= m <= 12:
        return None
    return _NOMS_DES_MOIS[m - 1] if a == year_n else f"{_NOMS_DES_MOIS[m - 1]} {a}"

AlertLevel = Literal["CRITIQUE", "AVERTISSEMENT", "INFO"]

#: Les règles que le moteur de comparaison sait produire (R01 à R10 et R12, R11 est retirée) : seules
#: celles-là peuvent être acquittées ou ignorées.
REGLES_CONNUES = frozenset(f"R{n:02d}" for n in range(1, 13) if n != 11)


@dataclass
class PayslipAlert:
    rule_id: str
    level: AlertLevel
    message: str
    field: str
    value_n: float
    value_n1: float
    delta_pct: float
    #: Écart en euros, bulletin moins rejeu. Positif : le bulletin est au-dessus.
    #: Les règles R comparent en pourcentage et laissent ce champ vide.
    delta_eur: float | None = None
    status: str = "active"  # active | acquittee | ignoree
    acquitted_by: Optional[str] = None
    acquitted_at: Optional[str] = None
    comment: Optional[str] = None


@dataclass
class ComparisonLine:
    libelle: str
    value_n: Optional[float]
    value_n1: Optional[float]
    delta_abs: Optional[float]
    delta_pct: Optional[float]
    alert_level: Optional[AlertLevel] = None
    unite: str = "eur"


@dataclass
class ComparisonResult:
    bulletin_n_id: str
    bulletin_n1_id: Optional[str]
    month_n: int
    year_n: int
    month_n1: Optional[int]
    year_n1: Optional[int]
    lines: List[ComparisonLine] = field(default_factory=list)
    alerts: List[PayslipAlert] = field(default_factory=list)
    has_critical: bool = False


def _to_float(v: Any) -> float:
    if v is None:
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _pct_fr(valeur: float) -> str:
    """« 14,0 % » : virgule décimale et espace avant le signe, comme partout à l'écran.

    Arrondi comme le tableau de l'écran (`toFixed(1)`) : sur la valeur exacte du
    nombre, la demie vers le haut. `f"{6.25:.1f}"` donnait « 6,2 % » quand le
    tableau disait « 6,3 % » (relevé J.1).
    """
    arrondi = Decimal(valeur).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return f"{arrondi}".replace(".", ",") + " %"


def _nombre_fr(valeur: float, decimales: int = 2) -> str:
    """« 1 951,19 » : virgule décimale, espace entre les milliers."""
    return f"{valeur:,.{decimales}f}".replace(",", " ").replace(".", ",")


def _pct_change(old: float, new: float) -> float:
    if old == 0:
        return 0.0 if new == 0 else 100.0
    return 100.0 * (new - old) / old


def _libelles_brut(calcul_du_brut: Any) -> set[str]:
    out: set[str] = set()
    if not isinstance(calcul_du_brut, list):
        return out
    for line in calcul_du_brut:
        if not isinstance(line, dict):
            continue
        lib = line.get("libelle")
        if lib is None:
            continue
        s = str(lib).strip()
        if s:
            out.add(s)
    return out


def _sum_travail_base_hours(calcul_du_brut: Any) -> float:
    total = 0.0
    if not isinstance(calcul_du_brut, list):
        return total
    for line in calcul_du_brut:
        if not isinstance(line, dict):
            continue
        if line.get("type") != "travail_base":
            continue
        total += _to_float(line.get("quantite"))
    return total


_LIBELLE_BASE = "Salaire de base"
_LIBELLE_ENTREE_SORTIE = "Absence pour entrée ou sortie"
# Temps payé : ces absences ne font pas baisser les heures travaillées de R08.
_ABSENCES_PAYEES = ("Absence congés payés", "Absence événement familial")


def _heures_lignes_reelles(calcul_du_brut: Any) -> tuple[float, float] | None:
    """(heures travaillées, référence) lues sur les lignes que le moteur écrit.

    Le moteur n'écrit aucun `type` sur ses lignes. La référence est l'horaire
    du « Salaire de base », moins une entrée ou une sortie en cours de mois ;
    les heures non travaillées sont les absences retenues (arrêt, absence non
    rémunérée ou injustifiée, férié non payé). None quand le bulletin porte des
    lignes typées `travail_base` (moteur forfait) ou n'a pas de salaire de base.
    """
    if not isinstance(calcul_du_brut, list):
        return None
    lignes = [ligne for ligne in calcul_du_brut if isinstance(ligne, dict)]
    if any(ligne.get("type") == "travail_base" for ligne in lignes):
        return None
    base = [ligne for ligne in lignes if str(ligne.get("libelle") or "").strip() == _LIBELLE_BASE]
    if not base:
        return None
    reference = sum(_to_float(ligne.get("quantite")) for ligne in base)
    absences = 0.0
    for ligne in lignes:
        libelle = str(ligne.get("libelle") or "").strip()
        if not _to_float(ligne.get("perte")):
            continue
        if libelle == _LIBELLE_ENTREE_SORTIE:
            reference -= _to_float(ligne.get("quantite"))
        elif libelle.startswith(_ABSENCES_PAYEES):
            continue
        elif ligne.get("is_arret_maladie") or libelle.startswith(("Absence", "Abs.")):
            absences += _to_float(ligne.get("quantite"))
    reference = max(reference, 0.0)
    return round(max(reference - absences, 0.0), 2), round(reference, 2)


# L'unité affichée d'une alerte, d'après le champ qu'elle compare ; euros sinon.
_UNITE_PAR_CHAMP = {
    "heures_travaillees": "h",
    "total_heures_supp": "h",
    "calcul_du_brut": "nombre",
    "bulletin_n1": "nombre",
}


def _heures_sup(bulletin: Dict[str, Any]) -> float:
    """Heures sup du mois sur les lignes de brut (structurelles comprises),
    comme la liste du mois et « Ce qui a changé » ; à défaut, le total du moteur."""
    lignes = bulletin.get("calcul_du_brut")
    total, vu = 0.0, False
    for ligne in lignes if isinstance(lignes, list) else []:
        libelle = str(ligne.get("libelle") or "") if isinstance(ligne, dict) else ""
        if "Heures suppl." in libelle and "major" in libelle.lower():
            total += _to_float(ligne.get("quantite"))
            vu = True
    return round(total, 2) if vu else _to_float(bulletin.get("total_heures_supp"))


def _heures_travaillees(calcul_du_brut: Any) -> float:
    lignes_reelles = _heures_lignes_reelles(calcul_du_brut)
    if lignes_reelles is not None:
        return lignes_reelles[0]
    return _sum_travail_base_hours(calcul_du_brut)


def _extract_values(bulletin: Dict[str, Any]) -> Dict[str, float]:
    """Extrait les agrégats utiles depuis un payslip_data."""
    sc = bulletin.get("structure_cotisations") or {}
    if not isinstance(sc, dict):
        sc = {}
    sn = bulletin.get("synthese_net") or {}
    if not isinstance(sn, dict):
        sn = {}
    return {
        "salaire_brut": _to_float(bulletin.get("salaire_brut")),
        "net_a_payer": _to_float(bulletin.get("net_a_payer")),
        "total_cotisations_salariales": _to_float(sc.get("total_salarial")),
        "heures_travaillees": _heures_travaillees(bulletin.get("calcul_du_brut")),
        "heures_supp": _heures_sup(bulletin),
        "acompte_verse": _to_float(sn.get("acompte_verse")),
        "frais": frais_du_bulletin(bulletin),
    }


def _apply_alerts_status_from_bulletin(
    alerts: List[PayslipAlert], alerts_status: Any
) -> None:
    if not isinstance(alerts_status, dict):
        return
    for a in alerts:
        entry = alerts_status.get(a.rule_id)
        if not isinstance(entry, dict):
            continue
        st = entry.get("status")
        if st in ("acquittee", "ignoree"):
            a.status = str(st)
            a.acquitted_by = entry.get("by") if isinstance(entry.get("by"), str) else None
            raw_at = entry.get("at")
            a.acquitted_at = str(raw_at) if raw_at is not None else None
            c = entry.get("comment")
            a.comment = str(c) if c is not None else None


def _reevaluate_has_critical(alerts: List[PayslipAlert]) -> bool:
    return any(a.level == "CRITIQUE" and a.status == "active" for a in alerts)


def compute_comparison(
    bulletin_n: Dict[str, Any],
    bulletin_n1: Optional[Dict[str, Any]],
    employee_context: Dict[str, Any] | None = None,
) -> ComparisonResult:
    """
    Compare les payslip_data N et N-1 et applique les règles R01–R10 et R12 (R11 retirée).

    Métadonnées attendues dans employee_context :
    - bulletin_n_id, month_n, year_n (obligatoires)
    - bulletin_n1_id, month_n1, year_n1 (si N-1 présent)
    - is_forfait_jour: bool
    - has_contract_change: bool
    - mois_precedent_incomplet: bool (mois d'entrée en cours de mois)
    - mois_precedent_repris: bool (le bulletin de comparaison vient de l'ancien
      logiciel : l'écart du net est un avertissement, pas un blocage)
    - year_repris, month_repris: le mois repris, nommé dans R12 et R03
    - monthly_contract_hours: float (défaut 151.67)
    - recent_nets_asc: liste [net_n-3, net_n-2, net_n-1, net_n] pour R10
    """
    ctx = employee_context or {}
    bulletin_n_id = str(ctx.get("bulletin_n_id", ""))
    month_n = int(ctx.get("month_n", 0))
    year_n = int(ctx.get("year_n", 0))
    bulletin_n1_id = ctx.get("bulletin_n1_id")
    month_n1 = ctx.get("month_n1")
    year_n1 = ctx.get("year_n1")

    vn = _extract_values(bulletin_n)
    v1 = _extract_values(bulletin_n1) if bulletin_n1 is not None else None

    lines: List[ComparisonLine] = []
    alerts: List[PayslipAlert] = []

    def add_line(
        libelle: str,
        key: str,
        alert_level: Optional[AlertLevel] = None,
        unite: str = "eur",
    ) -> None:
        val_n = vn[key]
        val_n1 = v1[key] if v1 is not None else None
        d_abs = (val_n - val_n1) if val_n1 is not None else None
        d_pct = _pct_change(val_n1, val_n) if val_n1 is not None else None
        lines.append(
            ComparisonLine(
                libelle=libelle,
                value_n=val_n,
                value_n1=val_n1,
                delta_abs=d_abs,
                delta_pct=d_pct,
                alert_level=alert_level,
                unite=unite,
            )
        )

    is_forfait = bool(ctx.get("is_forfait_jour", False))
    has_contract_change = bool(ctx.get("has_contract_change", False))
    lignes_reelles = _heures_lignes_reelles(bulletin_n.get("calcul_du_brut"))
    monthly_hours = (
        lignes_reelles[1]
        if lignes_reelles is not None
        else _to_float(ctx.get("monthly_contract_hours", 151.67))
    )

    # --- Lignes de synthèse ---
    add_line("Salaire brut", "salaire_brut")
    add_line("Net à payer", "net_a_payer")
    add_line("Cotisations salariales", "total_cotisations_salariales")
    add_line("Heures travaillées", "heures_travaillees", unite="h")
    add_line("Heures supplémentaires", "heures_supp", unite="h")
    add_line("Acompte versé", "acompte_verse")

    # Mois repris de l'ancien logiciel juste avant N (exclu de la comparaison,
    # R-085) et vrai mois de comparaison : nommés dans les messages.
    mois_repris = (
        _mois_en_clair(ctx.get("month_repris"), ctx.get("year_repris"), year_n)
        if ctx.get("mois_precedent_repris")
        else None
    )
    mois_compare = _mois_en_clair(month_n1, year_n1, year_n)

    # --- R12 : N-1 absent ---
    if bulletin_n1 is None:
        if ctx.get("mois_precedent_repris"):
            # Zone 404, 20/11 : « aucun bulletin N-1 validé » alors que septembre
            # existe, repris de l'ancien logiciel. On dit pourquoi on ne compare pas.
            message_r12 = (
                f"{(mois_repris or 'Le mois précédent').capitalize()} vient de l'ancien "
                "logiciel : pas de comparaison du net."
            )
        else:
            message_r12 = "Aucun bulletin N-1 validé trouvé pour la comparaison."
        alerts.append(
            PayslipAlert(
                rule_id="R12",
                level="INFO",
                message=message_r12,
                field="bulletin_n1",
                value_n=0.0,
                value_n1=0.0,
                delta_pct=0.0,
            )
        )

    if v1 is not None:
        d_brut = abs(_pct_change(v1["salaire_brut"], vn["salaire_brut"]))
        # Un remboursement de frais n'est pas du salaire : il fait bouger le net
        # sans que rien ne soit faux (MAJI, novembre : quatre bulletins bloqués
        # par leurs seules notes de frais).
        frais = bool(vn["frais"] or v1["frais"])
        net_n = round(vn["net_a_payer"] - vn["frais"], 2)
        net_n1 = round(v1["net_a_payer"] - v1["frais"], 2)
        le_net = "Le net à payer hors frais professionnels" if frais else "Le net à payer"
        d_net = abs(_pct_change(net_n1, net_n))
        d_cot = abs(_pct_change(v1["total_cotisations_salariales"], vn["total_cotisations_salariales"]))
        if ctx.get("mois_precedent_incomplet"):
            # Entré en cours de mois : quelques jours contre un mois plein. L'écart
            # ne dit rien et la RH n'a rien à faire.
            d_brut = d_net = d_cot = 0.0

        # R01 / R02 — salaire brut. R01 compare le brut TOTAL (heures sup,
        # primes, absences comprises) : les variables du mois le font bouger
        # sans que rien ne soit faux. Un avertissement, pas un blocage ; le net
        # à plus de 10 % (R03) reste critique (revue du 05/10).
        if d_brut > 5.0 and not has_contract_change:
            alerts.append(
                PayslipAlert(
                    rule_id="R01",
                    level="AVERTISSEMENT",
                    message=(
                        f"Le salaire brut a varié de {_pct_fr(d_brut)} "
                        "par rapport au dernier bulletin validé."
                    ),
                    field="salaire_brut",
                    value_n=vn["salaire_brut"],
                    value_n1=v1["salaire_brut"],
                    delta_pct=d_brut,
                )
            )
        elif 1.0 <= d_brut <= 5.0:
            alerts.append(
                PayslipAlert(
                    rule_id="R02",
                    level="AVERTISSEMENT",
                    message=(
                        f"Variation du salaire brut de {_pct_fr(d_brut)} "
                        "(seuil d'avertissement 1–5 %)."
                    ),
                    field="salaire_brut",
                    value_n=vn["salaire_brut"],
                    value_n1=v1["salaire_brut"],
                    delta_pct=d_brut,
                )
            )

        # R03 / R04 — net à payer. Face à un mois repris de l'ancien logiciel,
        # l'écart s'affiche sans bloquer la validation : la comparaison avec
        # l'ancien logiciel a été faite pendant la paie en double (Zone 404,
        # 17/11 : cinq bulletins bons, deux validables).
        if d_net > 10.0:
            repris = bool(ctx.get("mois_precedent_repris"))
            alerts.append(
                PayslipAlert(
                    rule_id="R03",
                    level="AVERTISSEMENT" if repris else "CRITIQUE",
                    message=(
                        f"{le_net} a varié de {_pct_fr(d_net)} "
                        + (
                            # Le mois repris est exclu : on compare au dernier
                            # mois calculé par Martine, plus ancien (Zone 404, 20/11).
                            f"par rapport à {mois_compare or 'un mois plus ancien'}, "
                            "dernier mois calculé par Martine ("
                            + (f"{mois_repris} vient" if mois_repris else "le mois précédent vient")
                            + " de l'ancien logiciel)."
                            if repris
                            else "(seuil critique > 10 %)."
                        )
                    ),
                    field="net_a_payer",
                    value_n=net_n,
                    value_n1=net_n1,
                    delta_pct=d_net,
                )
            )
        elif 5.0 <= d_net <= 10.0:
            alerts.append(
                PayslipAlert(
                    rule_id="R04",
                    level="AVERTISSEMENT",
                    message=(
                        f"{le_net} a varié de {_pct_fr(d_net)} "
                        "(seuil d'avertissement 5–10 %)."
                    ),
                    field="net_a_payer",
                    value_n=net_n,
                    value_n1=net_n1,
                    delta_pct=d_net,
                )
            )

        # R05 — cotisations
        if d_cot > 8.0:
            alerts.append(
                PayslipAlert(
                    rule_id="R05",
                    level="AVERTISSEMENT",
                    message=(
                        f"Variation des cotisations salariales de {_pct_fr(d_cot)} "
                        "(seuil > 8 %)."
                    ),
                    field="total_cotisations_salariales",
                    value_n=vn["total_cotisations_salariales"],
                    value_n1=v1["total_cotisations_salariales"],
                    delta_pct=d_cot,
                )
            )

        # R06 / R07 — libellés calcul_du_brut
        lib_n = _libelles_brut(bulletin_n.get("calcul_du_brut"))
        lib_n1 = _libelles_brut(bulletin_n1.get("calcul_du_brut") if bulletin_n1 else None)
        missing = sorted(lib_n1 - lib_n)
        new_ones = sorted(lib_n - lib_n1)
        # Une ligne absente n'est pas « une ligne de moins » : une prime remplacée
        # par une autre laisse autant de lignes de chaque côté (relevé J.1).
        if missing:
            n = len(missing)
            alerts.append(
                PayslipAlert(
                    rule_id="R06",
                    level="AVERTISSEMENT",
                    message=(
                        f"{pluriel(n, 'ligne')} {accord(n, 'absente')} ce mois, "
                        f"{accord(n, 'présente')} sur le bulletin de référence : "
                        + ", ".join(missing)
                        + "."
                    ),
                    field="calcul_du_brut",
                    value_n=float(len(lib_n)),
                    value_n1=float(len(lib_n1)),
                    delta_pct=float(len(missing)),
                )
            )
        if new_ones:
            n = len(new_ones)
            alerts.append(
                PayslipAlert(
                    rule_id="R07",
                    level="INFO",
                    message=(
                        f"{pluriel(n, 'ligne')} {accord(n, 'nouvelle')} ce mois, "
                        f"{accord(n, 'absente')} du bulletin de référence : "
                        + ", ".join(new_ones)
                        + "."
                    ),
                    field="calcul_du_brut",
                    value_n=float(len(lib_n)),
                    value_n1=float(len(lib_n1)),
                    delta_pct=float(len(new_ones)),
                )
            )

    # R08 — heures travaillées vs contrat
    if not is_forfait and monthly_hours > 0:
        if vn["heures_travaillees"] < 0.5 * monthly_hours:
            alerts.append(
                PayslipAlert(
                    rule_id="R08",
                    level="CRITIQUE",
                    message=(
                        f"Heures travaillées ({_nombre_fr(vn['heures_travaillees'])} h) "
                        f"inférieures à 50 % du volume contractuel ({_nombre_fr(monthly_hours)} h)."
                    ),
                    field="heures_travaillees",
                    value_n=vn["heures_travaillees"],
                    value_n1=v1["heures_travaillees"] if v1 else 0.0,
                    delta_pct=_pct_change(
                        v1["heures_travaillees"], vn["heures_travaillees"]
                    )
                    if v1
                    else 0.0,
                )
            )

    # R09 — heures supp
    if vn["heures_supp"] > 20.0:
        alerts.append(
            PayslipAlert(
                rule_id="R09",
                level="INFO",
                message=(
                    f"Heures supplémentaires élevées : {_nombre_fr(vn['heures_supp'])} h (> 20 h)."
                ),
                field="total_heures_supp",
                value_n=vn["heures_supp"],
                value_n1=v1["heures_supp"] if v1 else 0.0,
                delta_pct=_pct_change(v1["heures_supp"], vn["heures_supp"]) if v1 else 0.0,
            )
        )

    # R10 — baisse net 3 mois consécutifs
    recent = ctx.get("recent_nets_asc")
    if isinstance(recent, list) and len(recent) >= 4:
        nets = [_to_float(x) for x in recent[-4:]]
        if nets[3] < nets[2] < nets[1] < nets[0]:
            alerts.append(
                PayslipAlert(
                    rule_id="R10",
                    level="AVERTISSEMENT",
                    message=(
                        "Tendance à la baisse du net à payer sur trois mois consécutifs "
                        f"({_nombre_fr(nets[0])} → {_nombre_fr(nets[1])} → "
                        f"{_nombre_fr(nets[2])} → {_nombre_fr(nets[3])} €)."
                    ),
                    field="net_a_payer",
                    value_n=nets[3],
                    value_n1=nets[0],
                    delta_pct=_pct_change(nets[0], nets[3]),
                )
            )

    alerts_status = bulletin_n.get("alerts_status")
    _apply_alerts_status_from_bulletin(alerts, alerts_status)

    has_critical = _reevaluate_has_critical(alerts)

    return ComparisonResult(
        bulletin_n_id=bulletin_n_id,
        bulletin_n1_id=str(bulletin_n1_id) if bulletin_n1_id else None,
        month_n=month_n,
        year_n=year_n,
        month_n1=int(month_n1) if month_n1 is not None else None,
        year_n1=int(year_n1) if year_n1 is not None else None,
        lines=lines,
        alerts=alerts,
        has_critical=has_critical,
    )


def comparison_result_to_dict(result: ComparisonResult) -> dict[str, Any]:
    """Sérialisation plate pour FastAPI / Pydantic."""

    def alert_to_dict(a: PayslipAlert) -> dict[str, Any]:
        return {
            "rule_id": a.rule_id,
            "level": a.level,
            "message": a.message,
            "field": a.field,
            "value_n": a.value_n,
            "value_n1": a.value_n1,
            "delta_pct": a.delta_pct,
            "status": a.status,
            "acquitted_by": a.acquitted_by,
            "acquitted_at": a.acquitted_at,
            "comment": a.comment,
            "unite": _UNITE_PAR_CHAMP.get(a.field, "eur"),
        }

    def line_to_dict(ln: ComparisonLine) -> dict[str, Any]:
        return {
            "libelle": ln.libelle,
            "value_n": ln.value_n,
            "value_n1": ln.value_n1,
            "delta_abs": ln.delta_abs,
            "delta_pct": ln.delta_pct,
            "alert_level": ln.alert_level,
            "unite": ln.unite,
        }

    return {
        "bulletin_n_id": result.bulletin_n_id,
        "bulletin_n1_id": result.bulletin_n1_id,
        "month_n": result.month_n,
        "year_n": result.year_n,
        "month_n1": result.month_n1,
        "year_n1": result.year_n1,
        "lines": [line_to_dict(x) for x in result.lines],
        "alerts": [alert_to_dict(x) for x in result.alerts],
        "has_critical": result.has_critical,
    }
