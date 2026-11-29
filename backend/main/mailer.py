"""Optional SMTP. Signup still works when no mail server is configured."""

from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage


def smtp_configured() -> bool:
    return bool((os.getenv("SMTP_HOST") or "").strip())


def send_mail(to: str, subject: str, body: str) -> bool:
    host = (os.getenv("SMTP_HOST") or "").strip()
    if not host:
        return False
    port = int((os.getenv("SMTP_PORT") or "587").strip() or "587")
    user = (os.getenv("SMTP_USER") or "").strip()
    password = os.getenv("SMTP_PASSWORD") or ""
    sender = (os.getenv("SMTP_FROM") or user or "noreply@ripplica.com").strip()
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = to
    message.set_content(body)
    with smtplib.SMTP(host, port, timeout=20) as smtp:
        if port != 25:
            smtp.starttls()
        if user:
            smtp.login(user, password)
        smtp.send_message(message)
    return True
