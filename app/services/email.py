"""Tiny email sender using the standard library (no extra dependency)."""
import smtplib
from email.message import EmailMessage

from flask import current_app


def send_email(to: str, subject: str, body: str) -> bool:
    """Send a plain-text email. Returns True if actually sent via SMTP.

    When MAIL_SERVER is not configured the message is only logged, so the
    password-reset flow can still be tested locally.
    """
    cfg = current_app.config
    server = cfg.get("MAIL_SERVER")
    if not server:
        current_app.logger.warning(
            "MAIL_SERVER not configured - email NOT sent.\nTo: %s\nSubject: %s\n%s",
            to, subject, body,
        )
        return False

    msg = EmailMessage()
    msg["To"] = to
    msg["From"] = cfg.get("MAIL_DEFAULT_SENDER") or cfg.get("MAIL_USERNAME")
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(server, cfg.get("MAIL_PORT", 587), timeout=15) as smtp:
            if cfg.get("MAIL_USE_TLS", True):
                smtp.starttls()
            if cfg.get("MAIL_USERNAME"):
                smtp.login(cfg["MAIL_USERNAME"], cfg.get("MAIL_PASSWORD", ""))
            smtp.send_message(msg)
        return True
    except Exception:  # never crash the request because email failed
        current_app.logger.exception("Failed to send email to %s", to)
        return False
