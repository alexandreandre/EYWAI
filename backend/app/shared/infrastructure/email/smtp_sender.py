"""
Transport SMTP partagé (reset mot de passe, support, tests admin).
Lit la configuration effective via platform_settings (DB active ou repli env).

Point de passage de tous les e-mails de Martine. Une société de test est fictive :
quand l'envoi part d'elle (`company_id`), seuls ses comptes côté RH reçoivent ;
aucun salarié ne reçoit rien, l'envoi retenu est journalisé.
"""

from __future__ import annotations

import smtplib
import ssl
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Optional, Sequence, Tuple

from app.core import settings
from app.core.logging import get_logger, is_app_debug_enabled
from app.shared.domain.email_delivery import (
    is_direct_delivery_allowed,
    parse_email_allowlist,
)
from app.shared.infrastructure import societe_de_test as marque
from app.shared.infrastructure.email.destinataires_rh import adresses_rh
from app.modules.platform_settings.application.email_config import (
    get_resolved_email_config,
)
from app.modules.platform_settings.domain.value_objects import ResolvedEmailConfig

logger = get_logger("shared.email.smtp")

MESSAGE_SOCIETE_DE_TEST = (
    "Société de test : aucun e-mail n'est envoyé à ses salariés."
)


class SmtpMailSender:
    """Envoi d'e-mails via SMTP (config résolue à chaque envoi)."""

    def _load_config(self) -> ResolvedEmailConfig:
        return get_resolved_email_config()

    def _connect(self, config: ResolvedEmailConfig) -> smtplib.SMTP:
        if config.smtp_security == "ssl":
            server: smtplib.SMTP = smtplib.SMTP_SSL(
                config.smtp_host, config.smtp_port, timeout=30
            )
        else:
            server = smtplib.SMTP(config.smtp_host, config.smtp_port, timeout=30)
            if config.smtp_security == "starttls":
                context = ssl.create_default_context()
                server.starttls(context=context)
        if config.smtp_user and config.smtp_password:
            server.login(config.smtp_user, config.smtp_password)
        return server

    def _handle_unconfigured(
        self,
        *,
        require_delivery: bool,
        context: str,
    ) -> Tuple[bool, Optional[str]]:
        if is_app_debug_enabled() and not require_delivery:
            logger.debug("Email simulé (%s) — SMTP non configuré", context)
            return True, None
        msg = "SMTP non configuré — impossible d'envoyer l'e-mail."
        logger.warning("%s (%s)", msg, context)
        return False, msg

    def _sans_les_salaries_d_une_societe_de_test(
        self,
        recipients: Sequence[str],
        subject: str,
        company_id: Optional[str],
    ) -> list[str]:
        """Société de test : seuls ses comptes côté RH reçoivent ; le reste est journalisé.

        Sans société connue, rien ne change. Une marque illisible laisse passer :
        l'invitation d'un salarié, seul envoi qui ouvre un compte, est refusée en
        amont pour une société de test (activation.invite_employee).
        """
        destinataires = list(recipients)
        if not company_id or not destinataires:
            return destinataires
        try:
            de_test = marque.est_societe_de_test(company_id)
        except Exception as exc:  # noqa: BLE001 - l'e-mail suit son cours habituel
            logger.warning("Marque société de test illisible (%s) : %s", company_id, exc)
            return destinataires
        if not de_test:
            return destinataires
        rh = adresses_rh(destinataires, company_id=company_id)
        gardes = [r for r in destinataires if r.strip().lower() in rh]
        retenus = len(destinataires) - len(gardes)
        if retenus:
            logger.info(
                "Société de test %s : e-mail « %s » non envoyé à %d salarié(s)",
                company_id,
                subject,
                retenus,
            )
        return gardes

    def _apply_forced_redirect(
        self,
        recipients: Sequence[str],
        subject: str,
        company_id: Optional[str] = None,
    ) -> Tuple[list[str], str]:
        """
        En environnement de test, force tous les destinataires vers l'adresse
        de redirection et reporte les destinataires prévus dans le sujet.

        Lecture dynamique de settings.EMAIL_FORCE_REDIRECT_TO : la valeur est
        résolue à chaque envoi, jamais capturée à l'import.

        `company_id` : la société d'où part l'envoi, quand elle est connue. Seuls ses
        comptes côté RH reçoivent alors en direct (24/11/2026) ; sans société, tout compte
        côté RH reçoit en direct, comme avant.
        """
        forced = settings.EMAIL_FORCE_REDIRECT_TO
        if not forced:
            return list(recipients), subject

        # Levée CIBLÉE, valable pour TOUS les flux (activation, reset,
        # notifications) : une adresse allowlistée reçoit ses e-mails en
        # direct — sinon un utilisateur de la vague 0 serait joignable à
        # l'invitation mais sourd au reset de mot de passe.
        allowlist = parse_email_allowlist(settings.ACTIVATION_EMAIL_ALLOWLIST)
        # Et, depuis le 03/11/2026, les comptes côté RH (admin, rh, collaborateur_rh,
        # custom avec droits RH) : les collaborateurs restent redirigés. Depuis le 24/11,
        # ceux de la société d'envoi seulement, quand elle est connue.
        hors_liste = [r for r in recipients if not is_direct_delivery_allowed(r, allowlist)]
        if hors_liste:
            allowlist = allowlist | adresses_rh(hors_liste, company_id=company_id)
        direct = [
            r for r in recipients if is_direct_delivery_allowed(r, allowlist)
        ]
        redirected = [
            r for r in recipients if not is_direct_delivery_allowed(r, allowlist)
        ]
        if not redirected:
            logger.info("Email en envoi DIRECT (allowlist) malgré le redirect")
            return list(recipients), subject
        intended = ", ".join(redirected) or "?"
        logger.info("Email redirigé vers %s (dest. prévus %s)", forced, intended)
        return direct + [forced], f"[dest. {intended}] {subject}"

    def send_email_with_attachments(
        self,
        to_emails: Sequence[str],
        subject: str,
        text_content: str,
        html_content: str,
        attachments: Sequence[tuple[str, bytes, str]],
        *,
        require_delivery: bool = False,
        company_id: Optional[str] = None,
    ) -> Tuple[bool, Optional[str]]:
        """
        Envoie un e-mail HTML avec pièces jointes à une ou plusieurs adresses.
        Retourne (succès global, message_erreur).
        """
        recipients = [e.strip() for e in to_emails if e and e.strip()]
        recipients = self._sans_les_salaries_d_une_societe_de_test(
            recipients, subject, company_id
        )
        if not recipients:
            return True, None
        recipients, subject = self._apply_forced_redirect(
            recipients, subject, company_id=company_id
        )

        config = self._load_config()
        if not config.is_configured:
            return self._handle_unconfigured(
                require_delivery=require_delivery,
                context=subject,
            )

        try:
            msg = MIMEMultipart("mixed")
            msg["Subject"] = subject
            msg["From"] = config.from_header
            msg["To"] = ", ".join(recipients)
            if config.reply_to:
                msg["Reply-To"] = config.reply_to

            alt = MIMEMultipart("alternative")
            alt.attach(MIMEText(text_content, "plain", "utf-8"))
            alt.attach(MIMEText(html_content, "html", "utf-8"))
            msg.attach(alt)

            for filename, content, mime_type in attachments:
                maintype, _, subtype = (mime_type or "application/octet-stream").partition(
                    "/"
                )
                part = MIMEBase(maintype, subtype or "octet-stream")
                part.set_payload(content)
                encoders.encode_base64(part)
                part.add_header(
                    "Content-Disposition",
                    "attachment",
                    filename=filename,
                )
                msg.attach(part)

            with self._connect(config) as server:
                server.send_message(msg)

            logger.info("Email avec pièces jointes envoyé à %d destinataire(s)", len(recipients))
            return True, None
        except Exception as e:
            err = f"Échec envoi e-mail avec pièces jointes : {e}"
            logger.error(err, exc_info=True)
            return False, err

    def send_multipart_email(
        self,
        to_email: str,
        subject: str,
        text_content: str,
        html_content: str,
        *,
        require_delivery: bool = False,
        company_id: Optional[str] = None,
    ) -> Tuple[bool, Optional[str]]:
        """
        Envoie un e-mail texte + HTML.
        Retourne (succès, message_erreur).

        La levée ciblée du redirect global (allowlist d'envoi direct) est
        appliquée par _apply_forced_redirect — jamais par l'appelant.
        """
        if not self._sans_les_salaries_d_une_societe_de_test(
            [to_email], subject, company_id
        ):
            # Journalisé : rien ne part. Un envoi exigé (invitation) le dit.
            return (False, MESSAGE_SOCIETE_DE_TEST) if require_delivery else (True, None)
        recipients, subject = self._apply_forced_redirect(
            [to_email], subject, company_id=company_id
        )
        to_email = recipients[0]

        config = self._load_config()
        try:
            msg = MIMEMultipart("alternative")
            msg["Subject"] = subject
            msg["From"] = config.from_header
            msg["To"] = to_email
            if config.reply_to:
                msg["Reply-To"] = config.reply_to

            msg.attach(MIMEText(text_content, "plain", "utf-8"))
            msg.attach(MIMEText(html_content, "html", "utf-8"))

            if not config.is_configured:
                return self._handle_unconfigured(
                    require_delivery=require_delivery,
                    context=subject,
                )

            with self._connect(config) as server:
                server.send_message(msg)

            logger.info("Email envoyé")
            return True, None

        except Exception as e:
            err = f"Échec envoi e-mail : {e}"
            logger.error(err, exc_info=True)
            return False, err

    def send_password_reset_email(
        self,
        to_email: str,
        reset_token: str,
        user_name: Optional[str] = None,
    ) -> bool:
        config = self._load_config()
        reset_link = f"{config.frontend_url}/reset-password?token={reset_token}"

        text_content = f"""
Bonjour{" " + user_name if user_name else ""},

Vous avez demandé la réinitialisation de votre mot de passe.

Pour réinitialiser votre mot de passe, veuillez cliquer sur le lien suivant :
{reset_link}

Ce lien est valide pendant 1 heure.

Si vous n'avez pas demandé cette réinitialisation, vous pouvez ignorer cet e-mail.

Cordialement,
L'équipe Martine
"""

        html_content = f"""
<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <style>
        body {{
            font-family: Arial, sans-serif;
            line-height: 1.6;
            color: #333;
        }}
        .container {{
            max-width: 600px;
            margin: 0 auto;
            padding: 20px;
        }}
        .header {{
            background-color: #2563eb;
            color: white;
            padding: 20px;
            text-align: center;
            border-radius: 5px 5px 0 0;
        }}
        .content {{
            background-color: #f9fafb;
            padding: 30px;
            border: 1px solid #e5e7eb;
        }}
        .button {{
            display: inline-block;
            padding: 12px 24px;
            background-color: #2563eb;
            color: white;
            text-decoration: none;
            border-radius: 5px;
            margin: 20px 0;
        }}
        .footer {{
            text-align: center;
            padding: 20px;
            color: #6b7280;
            font-size: 12px;
        }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>Réinitialisation de mot de passe</h1>
        </div>
        <div class="content">
            <p>Bonjour{" " + user_name if user_name else ""},</p>
            <p>Vous avez demandé la réinitialisation de votre mot de passe.</p>
            <div style="text-align: center;">
                <a href="{reset_link}" class="button">Réinitialiser mon mot de passe</a>
            </div>
            <p style="font-size: 14px; color: #6b7280;">
                Ou copiez ce lien :<br><a href="{reset_link}">{reset_link}</a>
            </p>
            <p><strong>Ce lien est valide pendant 1 heure.</strong></p>
        </div>
        <div class="footer">
            <p>Cet e-mail a été envoyé par Martine</p>
        </div>
    </div>
</body>
</html>
"""

        ok, _ = self.send_multipart_email(
            to_email=to_email,
            subject="Réinitialisation de votre mot de passe",
            text_content=text_content.strip(),
            html_content=html_content,
            require_delivery=False,
        )
        return ok


_default_sender: SmtpMailSender | None = None


def get_smtp_mail_sender() -> SmtpMailSender:
    global _default_sender
    if _default_sender is None:
        _default_sender = SmtpMailSender()
    return _default_sender


def get_password_reset_smtp_sender() -> SmtpMailSender:
    """Alias de compatibilité pour les imports existants."""
    return get_smtp_mail_sender()
