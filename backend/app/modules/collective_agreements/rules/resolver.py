"""Résolution des grilles salariales CC selon la localisation de l'établissement."""

from __future__ import annotations

from datetime import date
from typing import Any, Optional


def departement_from_code_postal(code_postal: str | None) -> Optional[str]:
    """Déduit le code département depuis un code postal français."""
    cp = (code_postal or "").strip()
    if len(cp) < 2:
        return None
    if cp.startswith(("97", "98")):
        return cp[:3]
    if cp.startswith("20"):
        return "2A"
    dept = cp[:2]
    return dept.lstrip("0") or dept


def _normalize_dept(value: str) -> str:
    return value.strip().upper().lstrip("0") or "0"


def _dept_matches(departements: list[str], dept: str) -> bool:
    target = _normalize_dept(dept)
    for raw in departements:
        if _normalize_dept(str(raw)) == target:
            return True
        if str(raw).strip().upper() == dept.strip().upper():
            return True
    return False


def resolve_salaires_minima(
    rules: dict[str, Any],
    *,
    code_postal: str | None = None,
    departement: str | None = None,
) -> list[dict[str, Any]]:
    """
    Retourne la grille de minima applicable (liste coefficient → €).

    Priorité : département explicite → département depuis CP → grille nationale
    → grille unique → liste plate legacy `salaires_minima`.
    """
    grilles = rules.get("grilles_salaires") or []
    if not grilles:
        legacy = rules.get("salaires_minima") or []
        return list(legacy) if isinstance(legacy, list) else []

    dept = departement or departement_from_code_postal(code_postal)
    if dept:
        for grille in grilles:
            if not isinstance(grille, dict):
                continue
            deps = grille.get("departements") or []
            if deps and _dept_matches(deps, dept):
                minima = grille.get("minima") or []
                return list(minima) if isinstance(minima, list) else []

        dept_norm = _normalize_dept(dept)
        for grille in grilles:
            if not isinstance(grille, dict):
                continue
            libelle = str(grille.get("zone_libelle") or "").lower()
            if dept_norm in libelle or dept in libelle:
                minima = grille.get("minima") or []
                if minima:
                    return list(minima)

    for grille in grilles:
        if isinstance(grille, dict) and grille.get("zone_type") == "national":
            minima = grille.get("minima") or []
            return list(minima) if isinstance(minima, list) else []

    if len(grilles) == 1 and isinstance(grilles[0], dict):
        minima = grilles[0].get("minima") or []
        return list(minima) if isinstance(minima, list) else []

    legacy = rules.get("salaires_minima") or []
    return list(legacy) if isinstance(legacy, list) else []


def _date_effet(zone: dict[str, Any]) -> date | None:
    try:
        return date.fromisoformat(str(zone.get("date_effet") or "")[:10])
    except ValueError:
        return None


def _zones_a_la_date(zones: list[Any], a_la_date: date | None) -> list[Any]:
    """Les zones dans l'ordre où les lire à cette date.

    Une zone datée vaut à partir de sa date d'effet ; la plus récente passe
    avant les autres, et avant toute zone sans date (celle d'avant). Sans date
    de lecture, une zone datée ne compte pas : la lecture d'avant est gardée.
    """
    if a_la_date is None:
        return [z for z in zones if not (isinstance(z, dict) and _date_effet(z))]
    datees = [
        z for z in zones
        if isinstance(z, dict) and _date_effet(z) and _date_effet(z) <= a_la_date
    ]
    datees.sort(key=lambda z: _date_effet(z), reverse=True)
    sans_date = [z for z in zones if not (isinstance(z, dict) and _date_effet(z))]
    return datees + sans_date


def _zone_du_departement(zones: list[Any], dept: str) -> dict[str, Any] | None:
    """La première zone (dans l'ordre de lecture) qui nomme ce département."""
    for zone in zones:
        if not isinstance(zone, dict):
            continue
        deps = zone.get("departements") or []
        if deps and _dept_matches(deps, dept) and _valeur_float(zone) is not None:
            return zone
    return None


def _valeur_float(zone: dict[str, Any]) -> float | None:
    val = zone.get("valeur")
    if val is None:
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _resolve_zone_from_zones(
    zones: list[Any],
    *,
    code_postal: str | None = None,
    departement: str | None = None,
    a_la_date: date | None = None,
    territorial_seulement: bool = False,
) -> dict[str, Any] | None:
    """La zone qui donne la valeur (VP, etc.), ou None.

    `territorial_seulement` : seule une zone qui nomme le département compte
    (métallurgie : la valeur du point n'existe que par territoire, art. 142).
    Sinon, replis : libellé qui contient le département, zone nationale, zone unique.
    """
    if not zones:
        return None
    zones = _zones_a_la_date(zones, a_la_date)

    dept = departement or departement_from_code_postal(code_postal)
    if dept:
        zone = _zone_du_departement(zones, dept)
        if zone is not None:
            return zone
        if territorial_seulement:
            return None

        dept_norm = _normalize_dept(dept)
        for zone in zones:
            if not isinstance(zone, dict):
                continue
            libelle = str(zone.get("zone_libelle") or "").lower()
            if (dept_norm in libelle or dept in libelle) and _valeur_float(zone) is not None:
                return zone
    if territorial_seulement:
        return None

    for zone in zones:
        if (
            isinstance(zone, dict)
            and zone.get("zone_type") == "national"
            and _valeur_float(zone) is not None
        ):
            return zone

    if len(zones) == 1 and isinstance(zones[0], dict) and _valeur_float(zones[0]) is not None:
        return zones[0]

    return None


def _resolve_valeur_from_zones(
    zones: list[Any],
    *,
    code_postal: str | None = None,
    departement: str | None = None,
    a_la_date: date | None = None,
) -> float | None:
    """Résout une valeur numérique depuis une liste de zones (VP, etc.)."""
    zone = _resolve_zone_from_zones(
        zones, code_postal=code_postal, departement=departement, a_la_date=a_la_date
    )
    return _valeur_float(zone) if zone is not None else None


def resolve_valeur_point_detail(
    regles_prime: dict[str, Any],
    *,
    code_postal: str | None = None,
    departement: str | None = None,
    override: float | None = None,
    a_la_date: date | None = None,
    territorial_seulement: bool = False,
) -> dict[str, Any]:
    """La valeur du point et d'où elle vient.

    Retourne {"valeur", "source", "zone_libelle", "precision"} ; `source` vaut
    "societe" (saisie dans les réglages), "zone", "base" ou None (introuvable).
    Priorité : saisie de la société → zone → base_de_calcul.valeur (sauf
    `territorial_seulement`, où rien ne remplace la zone du territoire).
    """
    vide = {"valeur": None, "source": None, "zone_libelle": None, "precision": None}
    if override is not None:
        try:
            return {**vide, "valeur": float(override), "source": "societe"}
        except (TypeError, ValueError):
            pass

    zones = regles_prime.get("valeurs_point") or []
    if isinstance(zones, list) and zones:
        zone = _resolve_zone_from_zones(
            zones,
            code_postal=code_postal,
            departement=departement,
            a_la_date=a_la_date,
            territorial_seulement=territorial_seulement,
        )
        if zone is not None:
            return {
                "valeur": _valeur_float(zone),
                "source": "zone",
                "zone_libelle": zone.get("zone_libelle") or None,
                "precision": zone.get("precision") or None,
            }

    if territorial_seulement:
        return vide
    base = regles_prime.get("base_de_calcul") or {}
    legacy = base.get("valeur")
    if legacy is not None:
        try:
            return {**vide, "valeur": float(legacy), "source": "base"}
        except (TypeError, ValueError):
            return vide
    return vide


def resolve_valeur_point(
    regles_prime: dict[str, Any],
    *,
    code_postal: str | None = None,
    departement: str | None = None,
    override: float | None = None,
    a_la_date: date | None = None,
    territorial_seulement: bool = False,
) -> float | None:
    """
    Retourne la valeur du point applicable pour la prime d'ancienneté.

    Priorité : override entreprise → zone département → national → base_de_calcul.valeur.
    `a_la_date` : le mois du bulletin ; une zone datée (`date_effet`) n'y vaut
    qu'à partir de sa date. `territorial_seulement` : ni national, ni base.
    """
    return resolve_valeur_point_detail(
        regles_prime,
        code_postal=code_postal,
        departement=departement,
        override=override,
        a_la_date=a_la_date,
        territorial_seulement=territorial_seulement,
    )["valeur"]


def code_postal_from_entreprise(entreprise: dict[str, Any]) -> Optional[str]:
    """Lit le code postal établissement depuis le dict entreprise paie."""
    for key in ("adresse_code_postal", "code_postal"):
        val = entreprise.get(key)
        if val:
            return str(val).strip()
    adresse = entreprise.get("adresse")
    if isinstance(adresse, dict):
        cp = adresse.get("code_postal")
        if cp:
            return str(cp).strip()
    identification = entreprise.get("identification")
    if isinstance(identification, dict):
        adresse = identification.get("adresse")
        if isinstance(adresse, dict):
            cp = adresse.get("code_postal")
            if cp:
                return str(cp).strip()
    return None
