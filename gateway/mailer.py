"""Local/SMTP password-reset email delivery for AI Arcade."""

from __future__ import annotations

import smtplib
from email.message import EmailMessage

from gateway import config
from shared.arcade import setting


def send_reset_email(to_email: str, reset_code: str) -> None:
    """Send a password-reset email with the reset page link and separate one-time code."""
    host = setting("SMTP_HOST", "127.0.0.1")
    port = int(setting("SMTP_PORT", "1025"))
    sender = setting("SMTP_FROM", "noreply@ai-arcade.local")
    smtp_user = setting("SMTP_USER", "")
    smtp_pass = setting("SMTP_PASS", "").replace(" ", "")

    reset_page_url = f"{config.site_url()}/reset-password"

    msg = EmailMessage()
    msg["Subject"] = "AI Arcade password reset code"
    msg["From"] = sender
    msg["To"] = to_email
    msg.set_content(
        "We received a request to reset your AI Arcade password.\n\n"
        f"Open: {reset_page_url}\n"
        f"Reset code: {reset_code}\n\n"
        f"This code expires in {config.RESET_MINUTES} minutes and can be used once.\n"
        "If you did not request this, you can safely ignore this email.\n"
    )

    with smtplib.SMTP(host, port, timeout=10) as server:
        if smtp_user and smtp_pass:
            server.ehlo()
            try:
                server.starttls()
                server.ehlo()
            except smtplib.SMTPException:
                pass
            server.login(smtp_user, smtp_pass)
        server.send_message(msg)
