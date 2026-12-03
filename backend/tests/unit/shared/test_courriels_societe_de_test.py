"""Les salariés d'une société de test ne reçoivent aucun e-mail.

Une société de test est fictive, mais ses salariés peuvent venir d'une vraie DSN
déposée par un expert-comptable, avec de vraies adresses. Le transport SMTP, point
de passage de tous les e-mails, retient ceux qui partent d'une société de test vers
un compte qui n'en est pas RH, et le journalise. L'invitation d'un salarié y est
refusée en amont, avec un message clair.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.core import settings
from app.modules.activation.application import commands as activation
from app.modules.activation.infrastructure.email import send_activation_email
from app.modules.platform_settings.domain.value_objects import ResolvedEmailConfig
from app.shared.infrastructure.email import smtp_sender as mod

pytestmark = pytest.mark.unit

SOCIETE = "aaaaaaaa-1111-4111-8111-111111111111"
RH = "rh@exemple.fr"
SALARIE = "salarie@exemple.fr"


@pytest.fixture
def envois(monkeypatch):
    """Le vrai transport ; les messages sont capturés au lieu de partir."""
    config = ResolvedEmailConfig(
        smtp_host="smtp.test", smtp_port=587, smtp_user="u", smtp_password="p",
        smtp_security="starttls", from_email="no-reply@exemple.fr", from_name="MARTINE",
        reply_to=None, support_recipients=("contact@exemple.fr",),
        frontend_url="https://app.exemple.fr", source="environment",
    )
    monkeypatch.setattr(settings, "EMAIL_FORCE_REDIRECT_TO", None)
    monkeypatch.setattr(mod, "get_resolved_email_config", lambda: config)
    monkeypatch.setattr(
        mod, "adresses_rh",
        lambda emails, company_id=None: frozenset(e for e in emails if e.lower() == RH),
    )
    messages = []
    serveur = MagicMock()
    serveur.__enter__ = MagicMock(return_value=serveur)
    serveur.__exit__ = MagicMock(return_value=False)
    serveur.send_message.side_effect = messages.append
    monkeypatch.setattr(mod.SmtpMailSender, "_connect", lambda self, cfg: serveur)
    return messages


def _marque(monkeypatch, valeur):
    def lire(_company_id):
        if isinstance(valeur, Exception):
            raise valeur
        return valeur

    monkeypatch.setattr(mod.marque, "est_societe_de_test", lire)


def test_un_salarie_d_une_societe_de_test_ne_recoit_rien_et_c_est_journalise(
    monkeypatch, envois
):
    _marque(monkeypatch, True)
    # Le journal de l'application ne remonte pas toujours jusqu'à caplog (CI) :
    # on lit l'appel au journal lui-même.
    journal = MagicMock()
    monkeypatch.setattr(mod, "logger", journal)
    resultat = mod.SmtpMailSender().send_multipart_email(
        SALARIE, "Votre bulletin", "t", "<p>h</p>", company_id=SOCIETE
    )
    assert resultat == (True, None)
    assert envois == []
    gabarit, *valeurs = journal.info.call_args.args
    assert "non envoyé à %d salarié" in gabarit and valeurs[-1] == 1


def test_un_envoi_exige_dit_pourquoi_rien_n_est_parti(monkeypatch, envois):
    _marque(monkeypatch, True)
    ok, erreur = mod.SmtpMailSender().send_multipart_email(
        SALARIE, "Invitation", "t", "<p>h</p>", require_delivery=True, company_id=SOCIETE
    )
    assert (ok, erreur) == (False, mod.MESSAGE_SOCIETE_DE_TEST)
    assert envois == []


def test_le_rh_d_une_societe_de_test_recoit_seul(monkeypatch, envois):
    _marque(monkeypatch, True)
    mod.SmtpMailSender().send_email_with_attachments(
        [RH, SALARIE], "Absence", "t", "<p>h</p>", [], company_id=SOCIETE
    )
    assert [m["To"] for m in envois] == [RH]


def test_rien_pour_personne_si_aucun_rh_parmi_les_destinataires(monkeypatch, envois):
    _marque(monkeypatch, True)
    resultat = mod.SmtpMailSender().send_email_with_attachments(
        [SALARIE], "Document", "t", "<p>h</p>", [], company_id=SOCIETE
    )
    assert resultat == (True, None)
    assert envois == []


@pytest.mark.parametrize(
    ("marque", "company_id"),
    [(False, SOCIETE), (True, None), (RuntimeError("base indisponible"), SOCIETE)],
    ids=["vraie societe", "sans societe connue", "marque illisible"],
)
def test_hors_societe_de_test_rien_ne_change(monkeypatch, envois, marque, company_id):
    _marque(monkeypatch, marque)
    mod.SmtpMailSender().send_multipart_email(
        SALARIE, "Votre bulletin", "t", "<p>h</p>", company_id=company_id
    )
    assert [m["To"] for m in envois] == [SALARIE]


# ----- L'invitation d'un salarié -----


def test_l_invitation_passe_sa_societe_au_transport(monkeypatch, envois):
    _marque(monkeypatch, True)
    assert send_activation_email(
        to_email=SALARIE, prenom="A", societe="Test — Essai", raw_token="jeton",
        company_id=SOCIETE,
    ) is False
    assert envois == []


def test_l_invitation_d_un_salarie_d_une_societe_de_test_est_refusee(monkeypatch):
    monkeypatch.setattr(activation.marque, "est_societe_de_test", lambda _c: True)
    monkeypatch.setattr(
        activation.providers, "get_employee_for_activation",
        lambda _id: {"id": "e1", "company_id": SOCIETE, "email": SALARIE,
                     "employment_status": "actif", "user_id": None},
    )
    with patch.object(activation.activation_email, "send_activation_email") as envoi, \
         patch.object(activation, "_token_repository") as jetons:
        with pytest.raises(activation.SocieteDeTestError, match="Société de test"):
            activation.invite_employee("e1", SOCIETE, "rh-1")
    envoi.assert_not_called()
    jetons.create.assert_not_called()
