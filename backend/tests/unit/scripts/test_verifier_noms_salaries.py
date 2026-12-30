"""Le contrôle des noms réels trouve sa liste depuis un worktree (30/12/2026)."""

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SCRIPT = Path(__file__).resolve().parents[4] / "scripts" / "verifier_noms_salaries.py"


def _module():
    spec = importlib.util.spec_from_file_location("verifier_noms_salaries", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _git(dossier: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.hooksPath=/dev/null", *args],
        cwd=dossier, check=True, capture_output=True,
    )


def test_un_worktree_lit_la_liste_du_dossier_principal(tmp_path):
    principal = tmp_path / "depot"
    principal.mkdir()
    _git(principal, "init", "-q")
    _git(principal, "commit", "-q", "--allow-empty", "-m", "debut")
    listes = principal / "data" / "_outils"
    listes.mkdir(parents=True)
    (listes / "pseudonymes.json").write_text(json.dumps({"NOMFICTIF": "salarié 001"}), encoding="utf-8")
    copie = tmp_path / "copie"
    _git(principal, "worktree", "add", "-q", str(copie))

    module = _module()
    assert module.dossier_des_listes(principal).resolve() == listes.resolve()
    assert module.dossier_des_listes(copie).resolve() == listes.resolve()


def test_sans_depot_ni_liste_le_controle_ne_plante_pas(tmp_path):
    assert _module().dossier_des_listes(tmp_path) == tmp_path / "data/_outils"
