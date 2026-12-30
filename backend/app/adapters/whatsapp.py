from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx

from backend.app.config import get_settings


@dataclass
class MessageDispatchResult:
    provider_message_id: str
    channel: str
    recipient: str
    template_name: Optional[str]
    mode: str  # SESSION | TEMPLATE
    status: str


class WhatsAppProvider(ABC):
    @staticmethod
    def is_within_24h_window(last_inbound_at: Optional[datetime]) -> bool:
        if last_inbound_at is None:
            return False
        now = datetime.now(timezone.utc)
        if last_inbound_at.tzinfo is None:
            last_inbound_at = last_inbound_at.replace(tzinfo=timezone.utc)
        return (now - last_inbound_at) < timedelta(hours=24)

    @abstractmethod
    def send_precursor_chase(
        self,
        *,
        to_phone: str,
        supplier_name: str,
        precursor_cn_code: str,
        reporting_period: str,
        message_body: str,
        last_inbound_at: Optional[datetime] = None,
        template_name: str = "cbam_tier2_precursor_request_v1",
    ) -> MessageDispatchResult:
        """Send via 24h freeform session message if window open, else approved Meta template."""


class MockWhatsAppProvider(WhatsAppProvider):
    """Deterministic mock for dev and automated testing."""

    def __init__(self) -> None:
        self.sent_messages: list[MessageDispatchResult] = []

    def send_precursor_chase(
        self,
        *,
        to_phone: str,
        supplier_name: str,
        precursor_cn_code: str,
        reporting_period: str,
        message_body: str,
        last_inbound_at: Optional[datetime] = None,
        template_name: str = "cbam_tier2_precursor_request_v1",
    ) -> MessageDispatchResult:
        mode = "SESSION" if self.is_within_24h_window(last_inbound_at) else "TEMPLATE"
        result = MessageDispatchResult(
            provider_message_id=f"wamid.mock.{uuid.uuid4().hex[:12]}",
            channel="WHATSAPP",
            recipient=to_phone,
            template_name=None if mode == "SESSION" else template_name,
            mode=mode,
            status="MOCK_SENT",
        )
        self.sent_messages.append(result)
        return result


class MetaCloudWhatsAppProvider(WhatsAppProvider):
    """Meta WhatsApp Cloud API adapter with 24h session vs template enforcement."""

    def __init__(self, access_token: str, phone_number_id: str) -> None:
        self.access_token = access_token
        self.phone_number_id = phone_number_id

    def send_precursor_chase(
        self,
        *,
        to_phone: str,
        supplier_name: str,
        precursor_cn_code: str,
        reporting_period: str,
        message_body: str,
        last_inbound_at: Optional[datetime] = None,
        template_name: str = "cbam_tier2_precursor_request_v1",
    ) -> MessageDispatchResult:
        within_window = self.is_within_24h_window(last_inbound_at)
        mode = "SESSION" if within_window else "TEMPLATE"
        url = f"https://graph.facebook.com/v21.0/{self.phone_number_id}/messages"
        if within_window:
            payload = {
                "messaging_product": "whatsapp",
                "to": to_phone,
                "type": "text",
                "text": {"body": message_body},
            }
        else:
            payload = {
                "messaging_product": "whatsapp",
                "to": to_phone,
                "type": "template",
                "template": {
                    "name": template_name,
                    "language": {"code": "en"},
                    "components": [
                        {
                            "type": "body",
                            "parameters": [
                                {"type": "text", "text": supplier_name},
                                {"type": "text", "text": precursor_cn_code},
                                {"type": "text", "text": reporting_period},
                            ],
                        }
                    ],
                },
            }
        resp = httpx.post(
            url,
            headers={"Authorization": f"Bearer {self.access_token}"},
            json=payload,
            timeout=15.0,
        )
        resp.raise_for_status()
        msg_id = resp.json().get("messages", [{}])[0].get("id", f"wamid.{uuid.uuid4().hex[:10]}")
        return MessageDispatchResult(
            provider_message_id=msg_id,
            channel="WHATSAPP",
            recipient=to_phone,
            template_name=None if within_window else template_name,
            mode=mode,
            status="SENT",
        )


def get_whatsapp_provider() -> WhatsAppProvider:
    settings = get_settings()
    if (
        settings.whatsapp_provider == "meta"
        and settings.meta_wa_access_token
        and settings.meta_wa_phone_number_id
    ):
        return MetaCloudWhatsAppProvider(
            access_token=settings.meta_wa_access_token,
            phone_number_id=settings.meta_wa_phone_number_id,
        )
    return MockWhatsAppProvider()
