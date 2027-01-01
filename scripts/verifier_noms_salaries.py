#!/usr/bin/env python3
"""Refuse un commit qui ajoute le nom d'un salarié réel (dépôt public).

La liste des noms n'est jamais dans git : elle vit dans
`data/_outils/pseudonymes.json` (nom réel -> pseudonyme) et
`data/_outils/noms_regles.json` (mots ambigus), sur le poste. Sans ces
fichiers, le contrôle ne fait rien.

`data/_outils/salaries_actuels.json` (facultatif) ajoute les salariés en base :
« prénom nom » dans les deux ordres, et l'empreinte de leur numéro de sécurité
sociale. Il se refait avec `backend/scripts/lister_salaries_pour_le_garde.py` ;
au-delà de 60 jours, le contrôle le rappelle sans bloquer.

  verifier_noms_salaries.py            lignes ajoutées au commit en cours
  verifier_noms_salaries.py --message F    message de commit (fichier F)

Seules les lignes AJOUTÉES comptent : modifier un fichier qui porte déjà un
nom (un script de reprise, par exemple) ne bloque pas.
Contournement exceptionnel : git commit --no-verify.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent


def dossier_des_listes(racine: Path = RACINE) -> Path:
    """`data/_outils` du dépôt. Un worktree n'a pas de `data/` (hors git) : on
    prend celui du dossier principal, sinon le contrôle passerait sans liste."""
    ici = racine / "data/_outils"
    if (ici / "pseudonymes.json").exists():
        return ici
    commun = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
        capture_output=True, text=True, cwd=racine,
    ).stdout.strip()
    return Path(commun).parent / "data/_outils" if commun else ici


TABLE = dossier_des_listes() / "pseudonymes.json"
REGLES = dossier_des_listes() / "noms_regles.json"
ACTUELS = dossier_des_listes() / "salaries_actuels.json"
AGE_MAX_JOURS = 60
NIR = re.compile(r"(?<!\d)[12](?: ?\d){4}(?: ?[0-9AB])(?: ?\d){7}(?!\d{3})")
L = r"A-Za-zÀ-ÿ"


def motif() -> re.Pattern[str] | None:
    if not TABLE.exists():
        return None
    noms = json.loads(TABLE.read_text(encoding="utf-8"))
    regles = json.loads(REGLES.read_text(encoding="utf-8")) if REGLES.exists() else {}
    exclus = set(regles.get("exclus", []))
    maj = set(regles.get("majuscules_seulement", []))
    formes = []
    for nom in noms:
        if nom in exclus:
            continue
        formes.append(nom)
        if nom not in maj:
            formes.append(" ".join("-".join(p.capitalize() for p in w.split("-")) for w in nom.lower().split()))
    alt = "|".join(sorted(map(re.escape, formes), key=len, reverse=True))
    return re.compile(rf"(?<![{L}])({alt})(?![{L}])")


def simplifier(texte: str) -> str:
    """Minuscules, sans accent, un espace entre les mots."""
    sans_accent = unicodedata.normalize("NFD", texte).encode("ascii", "ignore").decode()
    return " ".join(re.findall(r"[a-z0-9]+", sans_accent.lower()))


def empreinte_nir(nir: str) -> str:
    return hashlib.sha256(re.sub(r"\W", "", nir).upper()[:13].encode()).hexdigest()


def controle_des_salaries_actuels(fichier: Path = ACTUELS):
    """Dit si une ligne porte le nom complet ou le numéro d'un salarié en base."""
    if not fichier.exists():
        return lambda ligne: False
    if time.time() - fichier.stat().st_mtime > AGE_MAX_JOURS * 86400:
        print(
            f"Liste des salariés de plus de {AGE_MAX_JOURS} jours : la refaire avec "
            "backend/scripts/lister_salaries_pour_le_garde.py"
        )
    liste = json.loads(fichier.read_text(encoding="utf-8"))
    nirs = set(liste.get("nirs", []))
    par_premier_mot: dict[str, list[str]] = {}
    for nom in liste.get("noms", []):
        par_premier_mot.setdefault(nom.split()[0], []).append(f" {nom} ")

    def fautive(ligne: str) -> bool:
        if any(empreinte_nir(x.group()) in nirs for x in NIR.finditer(ligne)):
            return True
        texte = f" {simplifier(ligne)} "
        return any(nom in texte for mot in set(texte.split()) for nom in par_premier_mot.get(mot, ()))

    return fautive


def lignes_ajoutees() -> list[tuple[str, str]]:
    diff = subprocess.run(
        ["git", "diff", "--cached", "-U0", "--no-color", "--diff-filter=ACMR"],
        capture_output=True, text=True, errors="replace", cwd=RACINE,
    ).stdout
    fichier, sortie = "", []
    for ligne in diff.split("\n"):
        if ligne.startswith("+++ "):
            fichier = ligne[6:] if ligne.startswith("+++ b/") else ""
        elif ligne.startswith("+") and fichier:
            sortie.append((fichier, ligne[1:]))
    return sortie


def main() -> int:
    m = motif()
    if m is None:
        return 0
    if "--message" in sys.argv:
        texte = Path(sys.argv[sys.argv.index("--message") + 1]).read_text(encoding="utf-8", errors="replace")
        actuel = controle_des_salaries_actuels()
        trouves = sorted(
            {x.group(1) for x in m.finditer(texte)} | {l.strip() for l in texte.split("\n") if actuel(l)}
        )
        if trouves:
            print(f"commit-msg : le message nomme un salarié ({', '.join(trouves)}). Dépôt public : utiliser un pseudonyme.")
            return 1
        return 0
    actuel = controle_des_salaries_actuels()
    fautes = [(f, l) for f, l in lignes_ajoutees() if m.search(l) or actuel(l)]
    if fautes:
        print("pre-commit : nom ou numéro de sécurité sociale d'un salarié réel dans les lignes ajoutées (dépôt public) :")
        for f, l in fautes[:20]:
            print(f"  {f} : {m.sub(lambda x: '[' + x.group(1) + ']', l.strip())[:140]}")
        print("Remplacer par le pseudonyme (data/_outils/pseudonymes.json) ou un nom fictif.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
