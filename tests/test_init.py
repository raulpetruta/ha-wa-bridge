"""Setup, service routing, legacy notify service, and event tagging tests."""

from __future__ import annotations

import pytest
from unittest.mock import MagicMock
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.wa_bridge.const import (
    ATTR_CONFIG_ENTRY_ID,
    ATTR_INSTANCE,
    CONF_HOST,
    CONF_TOKEN,
    DOMAIN,
    EVENT_MESSAGE_RECEIVED,
    SERVICE_SEND_MESSAGE,
    SERVICE_SEND_POLL,
)
from custom_components.wa_bridge.helpers import normalize_host

TOKEN = "0123456789abcdef"
HOST1 = "ws://localhost:3000"
HOST2 = "ws://localhost:3001"


def _entry(host: str, title: str, unique_id: str | None = None) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title=title,
        unique_id=unique_id or normalize_host(host),
        data={CONF_HOST: host, CONF_TOKEN: TOKEN},
        version=2,
    )


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_services_route_to_first_bridge_by_default(
    hass: HomeAssistant, fake_bridges
):
    """wa_bridge.send_message without config_entry_id hits the first entry."""
    entry1 = _entry(HOST1, "WhatsApp")
    entry2 = _entry(HOST2, "WhatsApp 2")
    await _setup(hass, entry1)
    await _setup(hass, entry2)
    bridge1, bridge2 = fake_bridges

    await hass.services.async_call(
        DOMAIN,
        SERVICE_SEND_MESSAGE,
        {"number": "40741111111", "message": "hello"},
        blocking=True,
    )
    bridge1.send_message.assert_awaited_once()
    bridge2.send_message.assert_not_awaited()


async def test_services_route_to_named_entry(hass: HomeAssistant, fake_bridges):
    """config_entry_id picks the second bridge."""
    entry1 = _entry(HOST1, "WhatsApp")
    entry2 = _entry(HOST2, "WhatsApp 2")
    await _setup(hass, entry1)
    await _setup(hass, entry2)
    bridge1, bridge2 = fake_bridges

    await hass.services.async_call(
        DOMAIN,
        SERVICE_SEND_MESSAGE,
        {
            "number": "40741111111",
            "message": "hello",
            ATTR_CONFIG_ENTRY_ID: entry2.entry_id,
        },
        blocking=True,
    )
    bridge2.send_message.assert_awaited_once()
    bridge1.send_message.assert_not_awaited()


async def test_service_unknown_entry_id_raises(hass: HomeAssistant, fake_bridges):
    """An unknown config_entry_id is a ServiceValidationError, not a silent no-op."""
    entry1 = _entry(HOST1, "WhatsApp")
    await _setup(hass, entry1)

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SEND_MESSAGE,
            {
                "number": "40741111111",
                "message": "hello",
                ATTR_CONFIG_ENTRY_ID: "not-an-entry",
            },
            blocking=True,
        )


async def test_service_unloaded_entry_id_raises(hass: HomeAssistant, fake_bridges):
    """A real but unloaded entry id is rejected with a clear error."""
    entry1 = _entry(HOST1, "WhatsApp")
    entry2 = _entry(HOST2, "WhatsApp 2")
    await _setup(hass, entry1)
    await _setup(hass, entry2)
    assert await hass.config_entries.async_unload(entry2.entry_id)
    await hass.async_block_till_done()

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SEND_MESSAGE,
            {
                "number": "40741111111",
                "message": "hello",
                ATTR_CONFIG_ENTRY_ID: entry2.entry_id,
            },
            blocking=True,
        )


async def test_notify_whatsapp_routing_and_removal(
    hass: HomeAssistant, fake_bridges
):
    """notify.whatsapp honors data.config_entry_id and dies with the last entry."""
    entry1 = _entry(HOST1, "WhatsApp")
    entry2 = _entry(HOST2, "WhatsApp 2")
    await _setup(hass, entry1)
    await _setup(hass, entry2)
    bridge1, bridge2 = fake_bridges

    assert hass.services.has_service("notify", "whatsapp")

    await hass.services.async_call(
        "notify",
        "whatsapp",
        {
            "message": "hi",
            "data": {"number": "40741111111", ATTR_CONFIG_ENTRY_ID: entry2.entry_id},
        },
        blocking=True,
    )
    bridge2.send_message.assert_awaited_once()
    bridge1.send_message.assert_not_awaited()

    await hass.services.async_call(
        "notify",
        "whatsapp",
        {"message": "hi", "data": {"number": "40741111111"}},
        blocking=True,
    )
    bridge1.send_message.assert_awaited_once()

    assert await hass.config_entries.async_unload(entry1.entry_id)
    await hass.async_block_till_done()
    assert hass.services.has_service("notify", "whatsapp")

    assert await hass.config_entries.async_unload(entry2.entry_id)
    await hass.async_block_till_done()
    assert not hass.services.has_service("notify", "whatsapp")


async def test_get_groups_returns_response(hass: HomeAssistant, fake_bridges):
    """wa_bridge.get_groups returns the group list as a service response."""
    entry1 = _entry(HOST1, "WhatsApp")
    await _setup(hass, entry1)

    result = await hass.services.async_call(
        DOMAIN, "get_groups", {}, blocking=True, return_response=True
    )
    assert result == {
        "groups": [{"id": "120363012345678901@g.us", "name": "Family Group"}]
    }


async def test_get_groups_without_response_request(hass: HomeAssistant, fake_bridges):
    """Calling get_groups without return_response still works."""
    entry1 = _entry(HOST1, "WhatsApp")
    await _setup(hass, entry1)
    bridge = fake_bridges[0]

    await hass.services.async_call(DOMAIN, "get_groups", {}, blocking=True)
    bridge.get_groups.assert_awaited_once()


async def test_bridge_events_tagged_with_entry(hass: HomeAssistant, fake_bridges):
    """Events fired by a bridge carry config_entry_id and instance."""
    entry1 = _entry(HOST1, "WhatsApp")
    entry2 = _entry(HOST2, "WhatsApp 2")
    await _setup(hass, entry1)
    await _setup(hass, entry2)
    bridge1, bridge2 = fake_bridges

    events = []
    hass.bus.async_listen(EVENT_MESSAGE_RECEIVED, lambda event: events.append(event))

    await bridge2.event_callback(
        {"type": "message", "data": {"from": "40741111111@c.us", "body": "hello"}}
    )
    await hass.async_block_till_done()

    assert len(events) == 1
    assert events[0].data[ATTR_CONFIG_ENTRY_ID] == entry2.entry_id
    assert events[0].data[ATTR_INSTANCE] == "WhatsApp 2"
    assert events[0].data["body"] == "hello"

    await bridge1.event_callback(
        {"type": "message", "data": {"from": "40742222222@c.us", "body": "hi"}}
    )
    await hass.async_block_till_done()
    assert events[1].data[ATTR_CONFIG_ENTRY_ID] == entry1.entry_id
    assert events[1].data[ATTR_INSTANCE] == "WhatsApp"


async def test_devices_align_with_notify_entities(hass: HomeAssistant, fake_bridges):
    """Setup creates exactly one device per entry, matching notify DeviceInfo."""
    from homeassistant.helpers import device_registry as dr

    entry1 = _entry(HOST1, "WhatsApp")
    await _setup(hass, entry1)

    registry = dr.async_get(hass)
    devices = [
        device
        for device in registry.devices.values()
        if entry1.entry_id in device.config_entries
    ]
    assert len(devices) == 1
    assert devices[0].identifiers == {(DOMAIN, entry1.entry_id)}


async def test_disallowed_media_path_fails_loudly(hass: HomeAssistant, fake_bridges):
    """A media_path outside allowlist_external_dirs raises; nothing is sent."""
    entry = _entry(HOST1, "WhatsApp")
    await _setup(hass, entry)
    (bridge,) = fake_bridges

    with pytest.raises(HomeAssistantError, match="not allowed"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SEND_MESSAGE,
            {
                "number": "40741111111",
                "message": "hi",
                "media_path": "/not-allowed/photo.jpg",
            },
            blocking=True,
        )
    bridge.send_message.assert_not_awaited()


@pytest.mark.parametrize("source", [None, "media_url", "media_path"])
@pytest.mark.parametrize("expiration", [86400, "604800", 7776000])
async def test_message_expiration(hass, fake_bridges, tmp_path, source, expiration):
    from unittest.mock import AsyncMock, patch

    await _setup(hass, _entry(HOST1, "WhatsApp"))
    data = {"number": "4074", "message": "chart", "expiration": expiration}
    session = MagicMock()
    if source == "media_url":
        data[source] = "https://example.org/chart.png"
        response = MagicMock()
        response.headers = {"Content-Type": "image/png"}
        response.read = AsyncMock(return_value=b"x")
        session.get.return_value.__aenter__.return_value = response
    elif source == "media_path":
        chart = tmp_path / "chart.png"
        chart.write_bytes(b"x")
        hass.config.allowlist_external_dirs.add(str(tmp_path))
        data[source] = str(chart)
    with patch("custom_components.wa_bridge.async_get_clientsession", return_value=session):
        await hass.services.async_call(DOMAIN, SERVICE_SEND_MESSAGE, data, blocking=True)
    call = fake_bridges[0].send_message.await_args
    assert call.kwargs["expiration"] == int(expiration)
    assert call.args[1] == "chart"
    if source:
        assert call.args[4]["mimetype"] == "image/png"
        assert call.args[4]["data"] == "eA=="
    else:
        assert call.args[4] is None


@pytest.mark.parametrize("value", [None, True, 0, -1, 86400.5, "24h", [], {}])
async def test_invalid_expiration(hass, fake_bridges, value):
    await _setup(hass, _entry(HOST1, "WhatsApp"))
    with pytest.raises(ServiceValidationError, match="expiration"):
        await hass.services.async_call(
            DOMAIN, SERVICE_SEND_MESSAGE,
            {"number": "4074", "message": "test", "expiration": value},
            blocking=True,
        )
    fake_bridges[0].send_message.assert_not_awaited()


@pytest.mark.parametrize("message", [None, "", "   "])
async def test_send_poll_missing_question(hass, fake_bridges, message):
    """A poll without a real question is rejected before reaching the bridge."""
    await _setup(hass, _entry(HOST1, "WhatsApp"))
    data = {"number": "4074", "options": ["A", "B"]}
    if message is not None:
        data["message"] = message
    with pytest.raises(ServiceValidationError, match="poll needs a question"):
        await hass.services.async_call(
            DOMAIN, SERVICE_SEND_POLL, data, blocking=True
        )
    fake_bridges[0].send_poll.assert_not_awaited()


@pytest.mark.parametrize(
    "options", [None, [], ["Only one"], ["A", "   "], "not-a-list"]
)
async def test_send_poll_too_few_options(hass, fake_bridges, options):
    """A poll needs at least two non-blank options."""
    await _setup(hass, _entry(HOST1, "WhatsApp"))
    data = {"number": "4074", "message": "Pick one"}
    if options is not None:
        data["options"] = options
    with pytest.raises(ServiceValidationError, match="at least two options"):
        await hass.services.async_call(
            DOMAIN, SERVICE_SEND_POLL, data, blocking=True
        )
    fake_bridges[0].send_poll.assert_not_awaited()


async def test_send_poll_keeps_templated_numbers(hass, fake_bridges):
    """Templates can render a question or options as numbers; send them as text."""
    await _setup(hass, _entry(HOST1, "WhatsApp"))
    await hass.services.async_call(
        DOMAIN,
        SERVICE_SEND_POLL,
        {"number": "4074", "message": 2026, "options": [10, 20, ""]},
        blocking=True,
    )
    args = fake_bridges[0].send_poll.await_args.args
    assert args[2] == "2026"
    assert args[3] == ["10", "20"]


async def test_gif_playback_reaches_bridge(
    hass: HomeAssistant, fake_bridges, tmp_path
):
    """An allowed media_path with gif_playback forwards media['gif_playback']."""
    entry = _entry(HOST1, "WhatsApp")
    await _setup(hass, entry)
    (bridge,) = fake_bridges

    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"mp4")
    hass.config.allowlist_external_dirs.add(str(tmp_path))

    await hass.services.async_call(
        DOMAIN,
        SERVICE_SEND_MESSAGE,
        {
            "number": "40741111111",
            "message": "loop it",
            "media_path": str(clip),
            "gif_playback": True,
        },
        blocking=True,
    )
    bridge.send_message.assert_awaited_once()
    media = bridge.send_message.await_args.args[4]
    assert media["gif_playback"] is True
    assert media["mimetype"] == "video/mp4"


async def test_media_url_failure_fails_loudly(hass: HomeAssistant, fake_bridges):
    """A broken media_url raises instead of sending the text alone."""
    from unittest.mock import patch

    entry = _entry(HOST1, "WhatsApp")
    await _setup(hass, entry)
    (bridge,) = fake_bridges

    session = MagicMock()
    session.get.side_effect = OSError("connection refused")
    with patch(
        "custom_components.wa_bridge.async_get_clientsession", return_value=session
    ), pytest.raises(HomeAssistantError, match="Could not download media"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SEND_MESSAGE,
            {
                "number": "40741111111",
                "message": "hi",
                "media_url": "http://127.0.0.1:9/x.jpg",
            },
            blocking=True,
        )
    bridge.send_message.assert_not_awaited()


async def test_send_message_fails_when_bridge_not_ready(hass: HomeAssistant, fake_bridges):
    """A send while the bridge is down raises HomeAssistantError to the caller."""
    entry = _entry(HOST1, "WhatsApp")
    await _setup(hass, entry)
    (bridge,) = fake_bridges
    bridge.whatsapp_status = "disconnected"

    with pytest.raises(HomeAssistantError, match="not connected to WhatsApp"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SEND_MESSAGE,
            {"number": "40741111111", "message": "hi"},
            blocking=True,
        )
    bridge.send_message.assert_awaited_once()
