"""Une base Supabase en mémoire, pour suivre un état à travers plusieurs écritures.

Les doublures d'un seul appel ne disent pas ce que devient un solde quand on
génère, recalcule, supprime puis regénère un bulletin. Cette base garde ses
lignes d'un appel à l'autre et répond aux requêtes du client Supabase que le
code de paie utilise : select (avec alias de chemin JSON), eq, in_, gt/gte/lt/lte, is_, match, order,
limit, maybe_single, not_, insert, update, delete.

Usage : `base.brancher(monkeypatch)`.

Chaque écriture (insert, upsert, update) d'une table de la vraie base ne peut
viser que ses colonnes réelles (tests/fixtures/schema_colonnes.json, rafraîchi
par scripts/rafraichir_schema_colonnes.py) : le 03/12, une écriture jamais jouée
contre une vraie base a cassé au premier clic d'Elsa. Une table inconnue du
fichier (table de test) n'est pas vérifiée.
"""

from __future__ import annotations

import copy
import functools
import json
import re
import uuid
from pathlib import Path
from typing import Any

_CHEMINS_JSON = re.compile(r"(\w+)\s*:\s*(\w+)((?:\s*->>?\s*\w+)+)")


_SCHEMA = Path(__file__).resolve().parent.parent / "fixtures" / "schema_colonnes.json"


@functools.lru_cache(maxsize=1)
def _colonnes_reelles() -> dict[str, frozenset[str]]:
    return {table: frozenset(colonnes) for table, colonnes in json.loads(_SCHEMA.read_text()).items()}


def verifier_colonnes(table: str, valeur: Any) -> None:
    """Refuse l'écriture d'une colonne que la vraie table n'a pas."""
    connues = _colonnes_reelles().get(table)
    if connues is None:
        return
    lignes = valeur if isinstance(valeur, list) else [valeur]
    absentes = sorted({cle for ligne in lignes if isinstance(ligne, dict) for cle in ligne} - connues)
    if absentes:
        raise AssertionError(
            f"Écriture dans {table} : colonne(s) absente(s) de la vraie base : {', '.join(absentes)}. "
            "Le serveur refuserait cette écriture. Si une migration de ce lot l'ajoute, "
            "l'ajouter aussi à tests/fixtures/schema_colonnes.json."
        )


class _Reponse:
    def __init__(self, data: Any, count: int | None = None) -> None:
        self.data = data
        self.count = count


def _nombre(valeur: Any) -> float | None:
    try:
        return float(valeur)
    except (TypeError, ValueError):
        return None


def _egal(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is b
    na, nb = _nombre(a), _nombre(b)
    if na is not None and nb is not None and not isinstance(a, bool):
        return na == nb
    return str(a) == str(b)


class BaseEnMemoire:
    def __init__(self, tables: dict[str, list[dict]] | None = None) -> None:
        self.tables: dict[str, list[dict]] = {
            nom: [dict(l) for l in lignes] for nom, lignes in (tables or {}).items()
        }

    def table(self, nom: str) -> "_Requete":
        return _Requete(self, nom)

    def brancher(self, monkeypatch) -> None:
        """Toute requête du client Supabase passe par cette base.

        Sur chaque instance que tient un module, pas seulement sur celle de
        `app.core.database` : un test qui recharge ce module en crée une autre,
        et les modules importés avant gardent l'ancienne.
        """
        import sys

        from app.core import database

        classe = type(database.supabase)
        instances = {id(database.supabase): database.supabase}
        for module in list(sys.modules.values()):
            client = getattr(module, "supabase", None) if module is not None else None
            if isinstance(client, classe):
                instances[id(client)] = client
        for client in instances.values():
            monkeypatch.setattr(client, "table", self.table)

    def lignes(self, nom: str, **filtres: Any) -> list[dict]:
        return [
            l
            for l in self.tables.get(nom, [])
            if all(_egal(l.get(k), v) for k, v in filtres.items())
        ]

    def ligne(self, nom: str, **filtres: Any) -> dict:
        trouvees = self.lignes(nom, **filtres)
        assert len(trouvees) == 1, f"{nom} {filtres} : {len(trouvees)} ligne(s)"
        return trouvees[0]


class _Negation:
    """`.not_.in_(…)` : la négation du filtre qui suit, comme PostgREST."""

    def __init__(self, requete: "_Requete") -> None:
        self.requete = requete

    def __getattr__(self, nom: str):
        def filtre(*args: Any, **kwargs: Any) -> "_Requete":
            avant = len(self.requete.conditions)
            getattr(self.requete, nom)(*args, **kwargs)
            ajoutees = self.requete.conditions[avant:]
            del self.requete.conditions[avant:]
            self.requete.conditions.append(lambda l: not all(c(l) for c in ajoutees))
            return self.requete

        return filtre


class _Requete:
    def __init__(self, base: BaseEnMemoire, nom: str) -> None:
        self.base, self.nom = base, nom
        self.op = "select"
        self.valeur: Any = None
        self.conditions: list = []
        self.tri: list[tuple[str, bool]] = []
        self.plafond: int | None = None
        self.une_seule = False
        self.compter = False
        self.conflit: list[str] = []
        self.chemins: list[tuple[str, str, list[str]]] = []

    # --- opérations ---
    def select(self, *colonnes: Any, count: str | None = None, **_k: Any) -> "_Requete":
        self.compter = count is not None
        # `alias:colonne->cle` : l'alias d'un chemin JSON, comme PostgREST.
        self.chemins = [
            (alias, colonne, re.findall(r"\w+", suite))
            for alias, colonne, suite in _CHEMINS_JSON.findall(" ".join(str(c) for c in colonnes))
        ]
        return self

    def insert(self, valeur: Any) -> "_Requete":
        self.op, self.valeur = "insert", valeur
        return self

    def upsert(self, valeur: Any, on_conflict: str = "", **_k: Any) -> "_Requete":
        self.op, self.valeur = "upsert", valeur
        self.conflit = [c.strip() for c in on_conflict.split(",") if c.strip()]
        return self

    def update(self, valeur: dict) -> "_Requete":
        self.op, self.valeur = "update", valeur
        return self

    def delete(self) -> "_Requete":
        self.op = "delete"
        return self

    # --- filtres ---
    def eq(self, cle: str, valeur: Any) -> "_Requete":
        self.conditions.append(lambda l: _egal(l.get(cle), valeur))
        return self

    def neq(self, cle: str, valeur: Any) -> "_Requete":
        self.conditions.append(lambda l: not _egal(l.get(cle), valeur))
        return self

    def match(self, valeurs: dict) -> "_Requete":
        for cle, valeur in valeurs.items():
            self.eq(cle, valeur)
        return self

    def in_(self, cle: str, valeurs: Any) -> "_Requete":
        valeurs = list(valeurs)
        self.conditions.append(lambda l: any(_egal(l.get(cle), v) for v in valeurs))
        return self

    def is_(self, cle: str, valeur: Any) -> "_Requete":
        attendu = None if valeur in (None, "null") else valeur
        self.conditions.append(lambda l: l.get(cle) is attendu)
        return self

    def _compare(self, cle: str, valeur: Any, test) -> "_Requete":
        def condition(l: dict) -> bool:
            a, b = _nombre(l.get(cle)), _nombre(valeur)
            if a is None or b is None:
                return l.get(cle) is not None and test(str(l.get(cle)), str(valeur))
            return test(a, b)

        self.conditions.append(condition)
        return self

    def gt(self, cle: str, valeur: Any) -> "_Requete":
        return self._compare(cle, valeur, lambda a, b: a > b)

    def gte(self, cle: str, valeur: Any) -> "_Requete":
        return self._compare(cle, valeur, lambda a, b: a >= b)

    def lt(self, cle: str, valeur: Any) -> "_Requete":
        return self._compare(cle, valeur, lambda a, b: a < b)

    def lte(self, cle: str, valeur: Any) -> "_Requete":
        return self._compare(cle, valeur, lambda a, b: a <= b)

    def or_(self, _expression: str, **_k: Any) -> "_Requete":
        """Non interprété : ne s'emploie ici que sur des tables sans cas limite."""
        return self

    @property
    def not_(self) -> "_Negation":
        return _Negation(self)

    def order(self, cle: str, desc: bool = False, **_k: Any) -> "_Requete":
        self.tri.append((cle, desc))
        return self

    def limit(self, n: int) -> "_Requete":
        self.plafond = n
        return self

    def range(self, debut: int, fin: int) -> "_Requete":
        self.plafond = fin + 1
        return self

    def maybe_single(self) -> "_Requete":
        self.une_seule = True
        return self

    def single(self) -> "_Requete":
        self.une_seule = True
        return self

    # --- exécution ---
    def _selection(self) -> list[dict]:
        lignes = [l for l in self.base.tables.setdefault(self.nom, []) if all(c(l) for c in self.conditions)]
        for cle, desc in reversed(self.tri):
            lignes.sort(key=lambda l: (l.get(cle) is None, l.get(cle)), reverse=desc)
        if self.plafond is not None:
            lignes = lignes[: self.plafond]
        return lignes

    def execute(self) -> _Reponse:
        if self.op in ("insert", "upsert", "update"):
            verifier_colonnes(self.nom, self.valeur)
        table = self.base.tables.setdefault(self.nom, [])
        if self.op == "insert":
            nouvelles = self.valeur if isinstance(self.valeur, list) else [self.valeur]
            ajoutees = []
            for n in nouvelles:
                ligne = {"id": str(uuid.uuid4()), **copy.deepcopy(n)}
                table.append(ligne)
                ajoutees.append(copy.deepcopy(ligne))
            return _Reponse(ajoutees)
        if self.op == "upsert":
            nouvelles = self.valeur if isinstance(self.valeur, list) else [self.valeur]
            rendues = []
            for n in nouvelles:
                existante = next(
                    (l for l in table if all(_egal(l.get(c), n.get(c)) for c in self.conflit)),
                    None,
                ) if self.conflit else None
                if existante is not None:
                    existante.update(copy.deepcopy(n))
                    rendues.append(copy.deepcopy(existante))
                else:
                    ligne = {"id": str(uuid.uuid4()), **copy.deepcopy(n)}
                    table.append(ligne)
                    rendues.append(copy.deepcopy(ligne))
            return _Reponse(rendues)
        selection = self._selection()
        if self.op == "update":
            for l in selection:
                l.update(copy.deepcopy(self.valeur))
            return _Reponse([copy.deepcopy(l) for l in selection])
        if self.op == "delete":
            ids = {id(l) for l in selection}
            self.base.tables[self.nom] = [l for l in table if id(l) not in ids]
            return _Reponse([copy.deepcopy(l) for l in selection])
        rendues = [copy.deepcopy(l) for l in selection]
        for ligne in rendues:
            for alias, colonne, cles in self.chemins:
                valeur = ligne.get(colonne)
                for cle in cles:
                    valeur = valeur.get(cle) if isinstance(valeur, dict) else None
                ligne[alias] = valeur
        if self.une_seule:
            return _Reponse(rendues[0] if rendues else None)
        return _Reponse(rendues, count=len(rendues) if self.compter else None)
