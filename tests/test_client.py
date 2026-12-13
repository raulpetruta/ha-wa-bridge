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
    bridge.whatsapp_status = "ready"

    await bridge.send_message(441234567890, "hi")
    await bridge.send_message(None, "hi", group_id=120363430053938209)
    await bridge.send_message(None, "hi", group_name="Family", mentions=[441234567890])
    await bridge.send_broadcast([441234567890, "Family"], "hi")

    sent = bridge._ws.sent
    assert sent[0]["number"] == "441234567890"
    assert sent[1]["group_id"] == "120363430053938209"
    assert sent[2]["mentions"] == ["441234567890"]
    assert sent[3]["targets"] == ["441234567890", "Family"]


class _FakeMsg:
    """A TEXT websocket frame carrying JSON."""

    def __init__(self, data: dict):
        import json

        import aiohttp

        self.type = aiohttp.WSMsgType.TEXT
        self.data = json.dumps(data)


class _IterWS(_FakeWS):
    """Fake ws whose async iterator yields queued frames then blocks."""

    def __init__(self):
        super().__init__()
        self.frames: asyncio.Queue = asyncio.Queue()

    def __aiter__(self):
        return self

    async def __anext__(self):
        frame = await self.frames.get()
        if frame is None:
            raise StopAsyncIteration
        return frame


class _FakeSession:
    """Returns a ws_connect async context manager yielding a fixed ws."""

    def __init__(self, ws):
        self._ws = ws

    def ws_connect(self, host, headers=None):
        ws = self._ws

        class _CM:
            async def __aenter__(self):
                return ws

            async def __aexit__(self, *args):
                return False

        return _CM()


async def test_send_message_requires_connection(hass: HomeAssistant):
    """send_message raises when the websocket is closed or missing."""
    bridge = _bridge(hass)
    with pytest.raises(HomeAssistantError, match="not connected"):
        await bridge.send_message("4074", "hi")
    bridge._ws = _FakeWS(closed=True)
    with pytest.raises(HomeAssistantError, match="not connected"):
        await bridge.send_message("4074", "hi")


async def test_send_message_requires_linked_ready(hass: HomeAssistant):
    """QR and disconnected statuses raise before anything is sent."""
    bridge = _bridge(hass)
    bridge._ws = _FakeWS()

    bridge.whatsapp_status = "qr"
    with pytest.raises(HomeAssistantError, match="not linked to WhatsApp yet"):
        await bridge.send_message("4074", "hi")

    bridge.whatsapp_status = "disconnected"
    with pytest.raises(HomeAssistantError, match="status: disconnected"):
        await bridge.send_message("4074", "hi")

    assert bridge._ws.sent == []


async def test_send_message_ready_sends(hass: HomeAssistant):
    """A ready bridge sends the payload and keeps it as text types."""
    bridge = _bridge(hass)
    bridge._ws = _FakeWS()
    bridge.whatsapp_status = "ready"

    await bridge.send_message("4074", "hi", group_id="123")
    assert bridge._ws.sent[-1] == {
        "type": "send_message",
        "message": "hi",
        "number": "4074",
        "group_id": "123",
    }


@pytest.mark.parametrize("expiration", [86400, 604800, 7776000])
@pytest.mark.parametrize("media", [None, {"mimetype": "image/png", "data": "eA=="}])
async def test_message_expiration(hass: HomeAssistant, expiration, media):
    bridge = _bridge(hass)
    bridge._ws = _FakeWS()
    bridge.whatsapp_status = "ready"
    await bridge.send_message("4074", "chart", media=media, expiration=expiration)
    payload = bridge._ws.sent[-1]
    assert payload["expiration"] == expiration
    assert payload["message"] == "chart"
    assert payload.get("media") == media


async def test_status_frames_update_whatsapp_status(hass: HomeAssistant):
    """The receive loop tracks status and qr frames on whatsapp_status."""
    from unittest.mock import patch

    bridge = _bridge(hass)
    ws = _IterWS()
    session = _FakeSession(ws)

    with patch(
        "custom_components.wa_bridge.client.async_get_clientsession",
        return_value=session,
    ):
        task = hass.async_create_task(bridge.start())
        await asyncio.sleep(0)
        assert bridge.whatsapp_status is None

        await ws.frames.put(_FakeMsg({"type": "status", "status": "ready"}))
        await asyncio.sleep(0)
        assert bridge.whatsapp_status == "ready"

        await ws.frames.put(_FakeMsg({"type": "qr", "data": "QRDATA"}))
        await asyncio.sleep(0)
        assert bridge.whatsapp_status == "qr"

        # The loop exits when the ws closes: status resets.
        await ws.frames.put(None)
        await asyncio.sleep(0)
        await bridge.stop()
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):
            pass
