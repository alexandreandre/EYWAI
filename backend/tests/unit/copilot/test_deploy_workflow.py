"""Contrat statique du gate de sécurité Copilot avant déploiement."""

from pathlib import Path

import pytest
import yaml


pytestmark = pytest.mark.unit

REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
DEPLOY_WORKFLOW = REPOSITORY_ROOT / ".github" / "workflows" / "deploy.yml"
DEPLOY_TEST_ENV_WORKFLOW = (
    REPOSITORY_ROOT / ".github" / "workflows" / "deploy-test-env.yml"
)


def test_l_ancien_deploiement_est_retire_et_ne_deploie_rien():
    """
    L'ancien « Deploy » (push main → CI → Deploy) remettait sur le site de paie le
    code de la branche lancée, appliquait toutes les migrations en attente et
    remplaçait les variables du service (21/12/2026). Retiré le 25/12/2026 : il ne
    garde qu'un lancement à la main qui refuse. Le seul déploiement est
    deploy-test-env.yml.
    """
    workflow = yaml.safe_load(DEPLOY_WORKFLOW.read_text(encoding="utf-8"))
    # PyYAML lit la clé `on` comme le booléen True.
    declencheurs = workflow.get(True, workflow.get("on"))
    assert set(declencheurs) == {"workflow_dispatch"}, "Aucun déclenchement automatique."
    etapes = [etape for job in workflow["jobs"].values() for etape in job["steps"]]
    assert all("uses" not in etape for etape in etapes), "Ni checkout, ni action de déploiement."
    commandes = "\n".join(str(etape.get("run", "")) for etape in etapes)
    assert "gcloud" not in commandes
    assert "db push" not in commandes
    assert "exit 1" in commandes


def test_deploy_test_env_injects_openrouter_api_key():
    """Sans cette clé, calendrier IA (503) et copilote (500) cassent sur le test."""
    brut = DEPLOY_TEST_ENV_WORKFLOW.read_text(encoding="utf-8")
    assert "gcloud run deploy" in brut
    assert "OPENROUTER_API_KEY=${{ secrets.OPENROUTER_API_KEY }}" in brut
    assert "--set-env-vars" in brut or "--update-env-vars" in brut


def _commandes_du_deploiement_de_test() -> str:
    workflow = yaml.safe_load(DEPLOY_TEST_ENV_WORKFLOW.read_text(encoding="utf-8"))
    return "\n".join(
        str(etape.get("run", "")) for etape in workflow["jobs"]["deploy"]["steps"]
    )


def test_deploy_test_env_garde_les_variables_posees_dans_la_console():
    """
    `--set-env-vars` remplace TOUTES les variables du service à chaque
    déploiement : FRONTEND_URL, SMTP, SECRET_ENCRYPTION_KEY, l'allowlist…
    posées une fois dans la console disparaissaient au déploiement suivant.
    """
    commandes = _commandes_du_deploiement_de_test()
    assert "--set-env-vars" not in commandes
    assert "--clear-env-vars" not in commandes
    assert "--update-env-vars" in commandes
    deploiement_backend = next(
        bloc for bloc in commandes.split("gcloud run deploy")[1:] if "BACKEND_SERVICE" in bloc
    )
    assert "--update-env-vars" in deploiement_backend
    # Les garde-fous du test restent posés à chaque déploiement.
    assert "APP_ENV=test" in deploiement_backend
    assert "EMAIL_FORCE_REDIRECT_TO=${{ secrets.TEST_EMAIL_REDIRECT_TO }}" in deploiement_backend


def test_deploy_test_env_pose_frontend_url():
    """Sans FRONTEND_URL, les liens d'activation pointent vers localhost:8080."""
    workflow = yaml.safe_load(DEPLOY_TEST_ENV_WORKFLOW.read_text(encoding="utf-8"))
    etapes = workflow["jobs"]["deploy"]["steps"]
    noms = [etape.get("name", "") for etape in etapes]
    mise_a_jour = next(
        (etape for etape in etapes if "FRONTEND_URL=" in str(etape.get("run", ""))),
        None,
    )
    assert mise_a_jour is not None, "Aucune étape ne pose FRONTEND_URL."
    # Posée après le déploiement du frontend : son adresse n'est connue qu'alors.
    assert noms.index(mise_a_jour["name"]) > noms.index("Deploy frontend test")
    assert "--update-env-vars" in mise_a_jour["run"]
