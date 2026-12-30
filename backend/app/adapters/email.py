from __future__ import annotations

import smtplib
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from email.message import EmailMessage

import httpx

from backend.app.config import get_settings


@dataclass
class EmailDispatchResult:
    provider_message_id: str
    recipient: str
    subject: str
    status: str


class EmailProvider(ABC):
    @abstractmethod
    def send_email(self, *, to_email: str, subject: str, body: str) -> EmailDispatchResult:
        """Send compliance communication email."""


class MockEmailProvider(EmailProvider):
    def __init__(self) -> None:
        self.sent_emails: list[EmailDispatchResult] = []

    def send_email(self, *, to_email: str, subject: str, body: str) -> EmailDispatchResult:
        res = EmailDispatchResult(
            provider_message_id=f"email.mock.{uuid.uuid4().hex[:12]}",
            recipient=to_email,
            subject=subject,
            status="MOCK_SENT",
        )
        self.sent_emails.append(res)
        return res


class ResendEmailProvider(EmailProvider):
    def __init__(self, api_key: str, sender: str) -> None:
        self.api_key = api_key
        self.sender = sender

    def send_email(self, *, to_email: str, subject: str, body: str) -> EmailDispatchResult:
        resp = httpx.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "from": self.sender,
                "to": [to_email],
                "subject": subject,
                "text": body,
            },
            timeout=15.0,
        )
        resp.raise_for_status()
        return EmailDispatchResult(
            provider_message_id=resp.json().get("id", f"resend.{uuid.uuid4().hex[:10]}"),
            recipient=to_email,
            subject=subject,
            status="SENT",
        )


class SMTPEmailProvider(EmailProvider):
    def __init__(self, host: str, port: int, user: str, password: str, sender: str) -> None:
        self.host = host
        self.port = port
        self.user = user
        self.password = password
        self.sender = sender

    def send_email(self, *, to_email: str, subject: str, body: str) -> EmailDispatchResult:
        msg = EmailMessage()
        msg["From"] = self.sender
        msg["To"] = to_email
        msg["Subject"] = subject
        msg.set_content(body)
        with smtplib.SMTP(self.host, self.port, timeout=15) as server:
            server.starttls()
            if self.user and self.password:
                server.login(self.user, self.password)
            server.send_message(msg)
        return EmailDispatchResult(
            provider_message_id=f"smtp.{uuid.uuid4().hex[:12]}",
            recipient=to_email,
            subject=subject,
            status="SENT",
        )


def get_email_provider() -> EmailProvider:
    settings = get_settings()
    if settings.email_provider == "resend" and settings.resend_api_key:
        return ResendEmailProvider(settings.resend_api_key, settings.smtp_from)
    if settings.email_provider == "smtp" and settings.smtp_host:
        return SMTPEmailProvider(
            host=settings.smtp_host,
            port=settings.smtp_port,
            user=settings.smtp_user,
            password=settings.smtp_password,
            sender=settings.smtp_from,
        )
    return MockEmailProvider()
