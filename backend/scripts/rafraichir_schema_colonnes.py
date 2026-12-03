"""Rafraîchit tests/fixtures/schema_colonnes.json : les colonnes de chaque table
de la base, lues dans le schéma OpenAPI que publie son API REST (lecture seule,
aucune donnée).

La base en mémoire des tests unitaires (tests/unit/base_en_memoire.py) refuse
toute écriture d'une colonne absente de ce fichier ; le déploiement du test
refuse un fichier qui annonce une colonne absente de la vraie base
(supabase/controles/controle_colonnes.sql). Le 03/12, une écriture jamais jouée
contre une vraie base a cassé au premier clic d'Elsa.

Usage, depuis backend/ : .venv/bin/python scripts/rafraichir_schema_colonnes.py
(lit SUPABASE_URL et SUPABASE_SERVICE_ROLE_KEY ou SUPABASE_SERVICE_KEY dans
l'environnement ou dans backend/.env). Après une migration qui ajoute une
colonne, on peut aussi l'ajouter à la main au fichier, dans le même lot.
"""

from __future__ import annotations

import json
import os
import ssl
import urllib.request
from pathlib import Path

ICI = Path(__file__).resolve().parent.parent
FICHIER = ICI / "tests" / "fixtures" / "schema_colonnes.json"


def _env() -> dict[str, str]:
    valeurs: dict[str, str] = {}
    chemin = ICI / ".env"
    if chemin.exists():
        for ligne in chemin.read_text().splitlines():
            ligne = ligne.strip()
            if "=" in ligne and not ligne.startswith("#"):
                cle, valeur = ligne.split("=", 1)
                valeurs[cle] = valeur.strip().strip('"').strip("'")
    valeurs.update({k: v for k, v in os.environ.items() if k.startswith("SUPABASE_")})
    return valeurs


def main() -> None:
    env = _env()
    cle = env.get("SUPABASE_SERVICE_ROLE_KEY") or env["SUPABASE_SERVICE_KEY"]
    requete = urllib.request.Request(
        env["SUPABASE_URL"].rstrip("/") + "/rest/v1/",
        headers={"apikey": cle, "Authorization": f"Bearer {cle}", "Accept": "application/openapi+json"},
    )
    try:
        import certifi

        contexte = ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        contexte = ssl.create_default_context()
    spec = json.load(urllib.request.urlopen(requete, context=contexte))
    colonnes = {
        table: sorted((definition.get("properties") or {}).keys())
        for table, definition in (spec.get("definitions") or {}).items()
    }
    FICHIER.write_text(json.dumps(colonnes, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    print(f"{FICHIER.relative_to(ICI)} : {len(colonnes)} tables, {sum(map(len, colonnes.values()))} colonnes.")


if __name__ == "__main__":
    main()
