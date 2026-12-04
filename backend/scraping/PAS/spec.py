"""Spec orchestrateur PAS."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime
from pathlib import Path

from core.rate_spec import PersistenceMode, RateSpec, ScraperScript
from core.validation import ValidationResult
from core.year_utils import current_year

_DIR = Path(__file__).resolve().parent


def _core_signature(payload: dict) -> dict:
    sections = payload.get("sections", {})
    baremes_list = []
    period = f"mensuel_{current_year()}"
    for zone, tranches in sections.items():
        if isinstance(tranches, list):
            tranches = sorted(
                tranches,
                key=lambda x: float("inf") if x.get("plafond") is None else x["plafond"],
            )
            baremes_list.append(
                {"periode": period, "zone": zone, "tranches": tranches}
            )
    baremes_list.sort(key=lambda x: x["zone"])
    sig = {"baremes": baremes_list}
    # Date d'effet de la grille (légende BOFiP), quand la source la donne :
    # elle date le palier de l'historique ; `_equal` ne la compare pas.
    try:
        sig["effective_from"] = date.fromisoformat(str(payload.get("effective_from"))[:10]).isoformat()
    except ValueError:
        pass
    return sig


def _equal(a: dict, b: dict) -> bool:
    ba, bb = a.get("baremes", []), b.get("baremes", [])
    if len(ba) != len(bb):
        return False
    for za, zb in zip(ba, bb):
        if za.get("zone") != zb.get("zone"):
            return False
        ta, tb = za.get("tranches", []), zb.get("tranches", [])
        if len(ta) != len(tb):
            return False
        for xa, xb in zip(ta, tb):
            pa, pb = xa.get("plafond"), xb.get("plafond")
            if pa is None and pb is None:
                pass
            elif pa is None or pb is None:
                return False
            elif not math.isclose(float(pa), float(pb), abs_tol=1e-6):
                return False
            if not math.isclose(float(xa["taux"]), float(xb["taux"]), abs_tol=1e-6):
                return False
    return True


def _aujourd_hui() -> date:
    return datetime.now(UTC).date()


def _build(sig: dict, current_row: dict | None) -> dict:
    """Le barème à écrire : la grille relevée, et l'historique daté gardé.

    L'historique (`date_debut`, `baremes`) date les grilles successives : le
    moteur y lit celle d'un mois passé (`calcul_net.grille_pas_du_mois`). Le
    réécrire sans lui ferait recalculer janvier-avril 2026 avec la grille de
    mai. Une grille nouvelle ajoute son palier, daté par la légende BOFiP
    (« à compter du 1er mai … »), sinon du 1er du mois du relevé. Sans
    historique, le barème s'écrit comme avant.
    """
    out = {"baremes": sig.get("baremes") or []}
    courant = (current_row or {}).get("config_data") or {}
    if not isinstance(courant, dict):
        courant = {}
    historique = [dict(p) for p in courant.get("historique") or [] if isinstance(p, dict)]
    if not historique:
        return out
    dernier = max(historique, key=lambda p: str(p.get("date_debut")))
    if not _equal({"baremes": dernier.get("baremes") or []}, out):
        debut = sig.get("effective_from") or _aujourd_hui().replace(day=1).isoformat()
        historique = [p for p in historique if str(p.get("date_debut"))[:10] != debut]
        historique.append({"date_debut": debut, "baremes": out["baremes"]})
    out["historique"] = sorted(historique, key=lambda p: str(p.get("date_debut")))
    return out


def _validate(sig: dict) -> ValidationResult:
    if not sig.get("baremes"):
        return ValidationResult(False, "barèmes PAS vides")
    return ValidationResult(True)


SPEC = RateSpec(
    scraper_name="PAS",
    config_key="pas",
    scripts=[
        ScraperScript("PAS.py", str(_DIR / "PAS.py"), blocking=True),
        ScraperScript("PAS_AI.py", str(_DIR / "PAS_AI.py"), blocking=False),
    ],
    extract_signature=_core_signature,
    signatures_equal=_equal,
    validate_signature=_validate,
    build_config_data=_build,
    persistence_mode=PersistenceMode.FULL,
    primary_label="PAS.py",
)
