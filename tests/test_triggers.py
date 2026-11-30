"""Event trigger and device trigger tests, including per-entry filtering."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.wa_bridge import device_trigger, trigger
from custom_components.wa_bridge.const import (
    ATTR_CONFIG_ENTRY_ID,
    CONF_HOST,
    CONF_TOKEN,
    DOMAIN,
    EVENT_MESSAGE_RECEIVED,
)
from custom_components.wa_bridge.helpers import normalize_host

TOKEN = "0123456789abcdef"
HOST1 = "ws://localhost:3000"
HOST2 = "ws://localhost:3001"


def _entry(host: str, title: str) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title=title,
        unique_id=normalize_host(host),
        data={CONF_HOST: host, CONF_TOKEN: TOKEN},
        version=2,
    )


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _message_event(entry_id: str | None = None, **data) -> dict:
    payload = {"from": "40741111111@c.us", "body": "hello", "isGroup": False, **data}
    if entry_id:
        payload[ATTR_CONFIG_ENTRY_ID] = entry_id
    return payload


async def test_event_trigger_exposes_sender_fields(hass: HomeAssistant):
    """trigger.sender and trigger.sender_name mirror the event data."""
    action = AsyncMock()
    await trigger.async_attach_trigger(
        hass,
        trigger.TRIGGER_SCHEMA({"platform": "wa_bridge"}),
        action,
        {},
    )

    hass.bus.async_fire(
        EVENT_MESSAGE_RECEIVED,
        _message_event(
            "entry-1",
            sender="40741111111",
            senderName="Ana",
            chatName="Family Group",
            isGroup=True,
        ),
    )
    await hass.async_block_till_done()

    fired = action.await_args.args[0]["trigger"]
    assert fired["sender"] == "40741111111"
    assert fired["sender_name"] == "Ana"
    assert fired["description"] == "WhatsApp message from Ana (Family Group)"


def test_trigger_schema_accepts_old_and_new_configs():
    """Trigger configs without config_entry_id still validate."""
    old = trigger.TRIGGER_SCHEMA({"platform": "wa_bridge", "contains_text": "hi"})
    assert old["contains_text"] == "hi"
    assert ATTR_CONFIG_ENTRY_ID not in old

    new = trigger.TRIGGER_SCHEMA(
        {"platform": "wa_bridge", ATTR_CONFIG_ENTRY_ID: "abc123"}
    )
    assert new[ATTR_CONFIG_ENTRY_ID] == "abc123"


async def test_event_trigger_config_entry_filter(hass: HomeAssistant):
    """A config_entry_id trigger ignores events from the other bridge."""
    action = AsyncMock()
    await trigger.async_attach_trigger(
        hass,
        trigger.TRIGGER_SCHEMA(
            {"platform": "wa_bridge", ATTR_CONFIG_ENTRY_ID: "entry-1"}
        ),
        action,
        {},
    )
    await trigger.async_attach_trigger(
        hass,
        trigger.TRIGGER_SCHEMA({"platform": "wa_bridge"}),
        (unfiltered := AsyncMock()),
        {},
    )

    hass.bus.async_fire(EVENT_MESSAGE_RECEIVED, _message_event("entry-2"))
    hass.bus.async_fire(EVENT_MESSAGE_RECEIVED, _message_event("entry-1"))
    await hass.async_block_till_done()

    assert action.await_count == 1
    fired = action.await_args.args[0]["trigger"]
    assert fired["event"]["body"] == "hello"
    assert fired[ATTR_CONFIG_ENTRY_ID] == "entry-1"
    # The unfiltered trigger still sees everything.
    assert unfiltered.await_count == 2


async def test_device_trigger_listing_and_schema(hass: HomeAssistant, fake_bridges):
    """async_get_triggers returns a config that validates against TRIGGER_SCHEMA."""
    entry1 = _entry(HOST1, "WhatsApp")
    await _setup(hass, entry1)

    registry = dr.async_get(hass)
    device = registry.async_get_device(identifiers={(DOMAIN, entry1.entry_id)})
    assert device is not None

    triggers = await device_trigger.async_get_triggers(hass, device.id)
    assert len(triggers) == 1
    validated = device_trigger.TRIGGER_SCHEMA(triggers[0])
    assert validated["device_id"] == device.id
    assert validated["type"] == "message_received"


async def test_device_trigger_only_fires_for_own_entry(
    hass: HomeAssistant, fake_bridges
):
    """The device trigger bound to entry1's device ignores entry2's events."""
    entry1 = _entry(HOST1, "WhatsApp")
    entry2 = _entry(HOST2, "WhatsApp 2")
    await _setup(hass, entry1)
    await _setup(hass, entry2)
    bridge1, bridge2 = fake_bridges

    registry = dr.async_get(hass)
    device1 = registry.async_get_device(identifiers={(DOMAIN, entry1.entry_id)})
    assert device1 is not None

    action = AsyncMock()
    config = device_trigger.TRIGGER_SCHEMA(
        {
            "platform": "device",
            "domain": DOMAIN,
            "device_id": device1.id,
            "type": "message_received",
        }
    )
    await device_trigger.async_attach_trigger(hass, config, action, {})

    # Event produced by the second bridge must not reach this device trigger.
    await bridge2.event_callback(
        {"type": "message", "data": {"from": "40741111111@c.us", "body": "hi"}}
    )
    await hass.async_block_till_done()
    action.assert_not_awaited()

    await bridge1.event_callback(
        {"type": "message", "data": {"from": "40741111111@c.us", "body": "hi"}}
    )
    await hass.async_block_till_done()
    action.assert_awaited_once()
    fired = action.await_args.args[0]["trigger"]
    assert fired["device_id"] == device1.id
    assert fired["event"]["body"] == "hi"
    assert fired[ATTR_CONFIG_ENTRY_ID] == entry1.entry_id
