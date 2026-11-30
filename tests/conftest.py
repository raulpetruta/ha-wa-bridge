"""Shared fixtures for the WhatsApp Bridge integration tests."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Load the integration from custom_components/ for every test."""
    yield


@pytest.fixture
def mock_verify_connection():
    """Pretend every bridge accepts the API token without touching the network."""
    with patch(
        "custom_components.wa_bridge.config_flow._async_verify_connection",
        return_value=None,
    ) as mock:
        yield mock


class FakeBridge:
    """Drop-in for WhatsAppBridge that never opens a WebSocket."""

    def __init__(self, hass, host, token, on_auth_failed=None):
        self.host = host
        self.token = token
        self.event_callback = None
        self.started = False
        self.stopped = False
        self.whatsapp_status = "ready"

        async def _send_message(*args, **kwargs):
            if self.whatsapp_status not in ("ready", "authenticated"):
                from homeassistant.exceptions import HomeAssistantError

                raise HomeAssistantError(
                    "WhatsApp Bridge is not connected to WhatsApp right now "
                    f"(status: {self.whatsapp_status or 'unknown'}), so the "
                    "message was not sent."
                )

        self.send_message = AsyncMock(side_effect=_send_message)
        self.send_broadcast = AsyncMock()
        self.send_poll = AsyncMock()
        self.send_event = AsyncMock()
        self.get_groups = AsyncMock(
            return_value=[{"id": "120363012345678901@g.us", "name": "Family Group"}]
        )
        self.set_group_subject = AsyncMock()
        self.set_group_picture = AsyncMock()

    async def start(self, event_callback=None):
        self.started = True
        self.event_callback = event_callback

    async def stop(self):
        self.stopped = True


@pytest.fixture
def fake_bridges():
    """Patch WhatsAppBridge with FakeBridge and return the created instances."""
    bridges: list[FakeBridge] = []

    def factory(hass, host, token, on_auth_failed=None):
        bridge = FakeBridge(hass, host, token, on_auth_failed)
        bridges.append(bridge)
        return bridge

    with patch("custom_components.wa_bridge.WhatsAppBridge", factory):
        yield bridges
