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


def test_deployments_require_blocking_copilot_security_gate():
    workflow = yaml.safe_load(DEPLOY_WORKFLOW.read_text(encoding="utf-8"))
    jobs = workflow["jobs"]

    gate = jobs["copilot-security-gate"]
    assert gate.get("continue-on-error") is not True
    assert "if" not in gate, "Le gate doit s'exécuter pour chaque mode de déclenchement."

    uses = [step.get("uses", "") for step in gate["steps"]]
    assert "actions/checkout@v4" in uses
    assert "actions/setup-python@v5" in uses

    checkout = next(
        step for step in gate["steps"] if step.get("uses") == "actions/checkout@v4"
    )
    checkout_ref = checkout["with"]["ref"]
    assert "github.event.workflow_run.head_sha" in checkout_ref
    assert "github.sha" in checkout_ref

    setup_python = next(
        step for step in gate["steps"] if step.get("uses") == "actions/setup-python@v5"
    )
    assert setup_python["with"]["python-version"] == "3.11"

    commands = "\n".join(
        str(step.get("run", "")) for step in gate["steps"] if "run" in step
    )
    assert "requirements.txt" in commands
    assert "requirements-dev.txt" in commands
    assert "tests/unit/copilot" in commands
    assert "tests/integration/copilot" in commands
    assert "tests/unit/access_control" in commands

    assert "copilot-security-gate" in jobs["test-env"]["needs"]
    assert "copilot-security-gate" in jobs["production"]["needs"]


def test_production_ne_peut_pas_etre_deployee_avant_le_gate():
    """
    Aucun job hors `production` ne doit viser les services de production.

    Le job `staging` visait sirh-backend / sirh-frontend avec la base de prod :
    la production était déployée AVANT l'approbation, et le gate ne protégeait
    rien. Ce test empêche la situation de revenir.
    """
    brut = DEPLOY_WORKFLOW.read_text(encoding="utf-8")
    workflow = yaml.safe_load(brut)
    jobs = workflow["jobs"]

    assert "staging" not in jobs, (
        "Le job `staging` déployait en réalité la production : il a été remplacé "
        "par `test-env`. Ne pas le réintroduire sans services dédiés."
    )

    # Le déploiement de test doit viser des services suffixés -test et la base de test.
    test_env = jobs["test-env"]
    assert test_env["env"]["BACKEND_SERVICE_NAME"].endswith("-test")
    assert test_env["env"]["FRONTEND_SERVICE_NAME"].endswith("-test")

    etapes = "\n".join(str(e) for e in test_env["steps"])
    assert "SUPABASE_TEST_URL" in etapes, "Le test doit viser la base de test."
    assert "APP_ENV=test" in etapes, "Les garde-fous doivent être actifs."
    assert "secrets.SUPABASE_URL }}" not in etapes, (
        "Le déploiement de test ne doit jamais recevoir la base de production."
    )

    # La production reste derrière le déploiement de test.
    assert "test-env" in jobs["production"]["needs"]
    assert jobs["production"]["environment"] == "production"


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
    """Sans FRONTEND_URL, les liens d'activation pointent vers localhost:8080.

    Elle se pose avec l'adresse réelle du frontend, jamais avant de la connaître.
    Depuis la CI rapide (04/12), l'adresse d'un frontend déjà créé est relevée
    avant le déploiement (job « preparer ») et posée avec le déploiement du
    backend ; au tout premier déploiement, une étape de repli la pose après
    celui du frontend, quand son adresse existe enfin.
    """
    workflow = yaml.safe_load(DEPLOY_TEST_ENV_WORKFLOW.read_text(encoding="utf-8"))
    jobs = workflow["jobs"]
    deploy = jobs["deploy"]
    etapes = deploy["steps"]
    noms = [etape.get("name", "") for etape in etapes]
    poses = [etape for etape in etapes if "FRONTEND_URL=" in str(etape.get("run", ""))]
    assert poses, "Aucune étape ne pose FRONTEND_URL."
    for etape in poses:
        assert "--update-env-vars" in etape["run"]

    # 1. Adresse relevée avant : le frontend existant, lu par « preparer », dont dépend le déploiement.
    backend = etapes[noms.index("Deploy backend test")]
    if backend in poses:
        assert "preparer" in deploy["needs"]
        releve = next(
            etape
            for etape in jobs["preparer"]["steps"]
            if "adresse_publique=" in str(etape.get("run", ""))
        )
        assert 'gcloud run services describe "$FRONTEND_SERVICE"' in releve["run"]
        assert "needs.preparer.outputs.adresse_publique" in str(deploy["env"]["ADRESSE_PUBLIQUE"])
        # Seulement si l'adresse a été trouvée : jamais une adresse vide.
        assert "FRONTEND_URL=$ADRESSE_PUBLIQUE" in backend["run"]
        assert 'if [ -n "$ORIGINES" ]' in backend["run"]

    # 2. Repli : posée après le déploiement du frontend, quand l'adresse n'était pas connue avant.
    apres_frontend = [
        etape for etape in poses if noms.index(etape["name"]) > noms.index("Deploy frontend test")
    ]
    assert apres_frontend, "Aucune étape ne pose FRONTEND_URL après le déploiement du frontend."
    if backend in poses:
        assert all("ORIGINES == ''" in str(etape.get("if", "")) for etape in apres_frontend)
