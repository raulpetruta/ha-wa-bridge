"""WhatsAppBridge client tests: get_groups waiters, timeout, and errors."""

from __future__ import annotations

import asyncio

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.wa_bridge.client import WhatsAppBridge


class _FakeWS:
    """Minimal stand-in for an aiohttp WebSocket connection."""

    def __init__(self, closed: bool = False):
        self.closed = closed
        self.sent: list[dict] = []

    async def send_json(self, payload):
        self.sent.append(payload)

    async def close(self):
        self.closed = True


def _bridge(hass: HomeAssistant) -> WhatsAppBridge:
    return WhatsAppBridge(hass, "ws://127.0.0.1:3000", "token-token-token")


async def test_get_groups_not_connected_raises(hass: HomeAssistant):
    """get_groups fails immediately when no WebSocket is open."""
    bridge = _bridge(hass)
    with pytest.raises(HomeAssistantError, match="not connected"):
        await bridge.get_groups()

    bridge._ws = _FakeWS(closed=True)
    with pytest.raises(HomeAssistantError, match="not connected"):
        await bridge.get_groups()


async def test_get_groups_waiter_resolution(hass: HomeAssistant):
    """A get_groups_response resolves the pending waiter."""
    bridge = _bridge(hass)
    bridge._ws = _FakeWS()

    task = asyncio.create_task(bridge.get_groups())
    await asyncio.sleep(0)
    assert bridge._ws.sent == [{"type": "get_groups"}]
    assert len(bridge._group_waiters) == 1

    groups = [{"id": "1@g.us", "name": "Family"}]
    bridge._resolve_group_waiters({"type": "get_groups_response", "data": groups})
    assert await task == groups
    assert bridge._group_waiters == []


async def test_get_groups_waiter_error(hass: HomeAssistant):
    """An error response raises HomeAssistantError for the caller."""
    bridge = _bridge(hass)
    bridge._ws = _FakeWS()

    task = asyncio.create_task(bridge.get_groups())
    await asyncio.sleep(0)
    bridge._resolve_group_waiters(
        {"type": "get_groups_response", "data": [], "error": "boom"}
    )
    with pytest.raises(HomeAssistantError, match="boom"):
        await task


async def test_get_groups_timeout(hass: HomeAssistant):
    """No response within the timeout raises HomeAssistantError."""
    bridge = _bridge(hass)
    bridge._ws = _FakeWS()
    bridge._groups_timeout = 0.01

    with pytest.raises(HomeAssistantError, match="Timed out"):
        await bridge.get_groups()
    assert bridge._group_waiters == []


async def test_get_groups_waiters_failed_on_stop(hass: HomeAssistant):
    """stop() fails pending waiters instead of letting them hang."""
    bridge = _bridge(hass)
    bridge._ws = _FakeWS()

    task = asyncio.create_task(bridge.get_groups())
    await asyncio.sleep(0)
    await bridge.stop()
    with pytest.raises(HomeAssistantError, match="not connected"):
        await task


async def test_templated_numbers_are_sent_as_text(hass: HomeAssistant):
    """Ints from templates (#16) go out as strings, so long group ids stay exact."""
    bridge = _bridge(hass)
    bridge._ws = _FakeWS()

    await bridge.send_message(441234567890, "hi")
    await bridge.send_message(None, "hi", group_id=120363430053938209)
    await bridge.send_message(None, "hi", group_name="Family", mentions=[441234567890])
    await bridge.send_broadcast([441234567890, "Family"], "hi")

    sent = bridge._ws.sent
    assert sent[0]["number"] == "441234567890"
    assert sent[1]["group_id"] == "120363430053938209"
    assert sent[2]["mentions"] == ["441234567890"]
    assert sent[3]["targets"] == ["441234567890", "Family"]
