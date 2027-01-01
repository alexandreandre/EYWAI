"""Refait la liste locale des salariés que le contrôle des commits refuse.

Lecture seule sur la base. Écrit `data/_outils/salaries_actuels.json` (hors git) :
« prénom nom » dans les deux ordres, et l'empreinte SHA-256 des numéros de
sécurité sociale, jamais les numéros. Lu par `scripts/verifier_noms_salaries.py`.

  cd backend && set -a && source .env && set +a
  PYTHONPATH=. python scripts/lister_salaries_pour_le_garde.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from verifier_noms_salaries import ACTUELS, REGLES, empreinte_nir, simplifier  # noqa: E402

from app.core.database import supabase  # noqa: E402

PAGE = 1000


def main() -> None:
    salaries: list[dict] = []
    while True:
        page = (
            supabase.table("employees")
            .select("first_name,last_name,nom_usage,nir")
            .order("id")
            .range(len(salaries), len(salaries) + PAGE - 1)
            .execute()
            .data
            or []
        )
        salaries += page
        if len(page) < PAGE:
            break
    regles = json.loads(REGLES.read_text(encoding="utf-8")) if REGLES.exists() else {}
    exclus = {simplifier(x) for x in regles.get("exclus_complets", [])}
    noms: set[str] = set()
    for s in salaries:
        prenom = simplifier(s.get("first_name") or "")
        for champ in ("last_name", "nom_usage"):
            nom = simplifier(s.get(champ) or "")
            if len(prenom) > 1 and len(nom) > 1:
                noms |= {f"{prenom} {nom}", f"{nom} {prenom}"}
    nirs = {empreinte_nir(s["nir"]) for s in salaries if s.get("nir")}
    ACTUELS.write_text(
        json.dumps({"noms": sorted(noms - exclus), "nirs": sorted(nirs)}, ensure_ascii=False), encoding="utf-8"
    )
    print(f"{len(salaries)} salariés, {len(noms - exclus)} formes de noms, {len(nirs)} numéros : {ACTUELS}")


if __name__ == "__main__":
    main()
