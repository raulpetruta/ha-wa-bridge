"""Live trigger test: waits for a real group message containing WA_LIVE_TRIGGER_TEXT.

Skipped unless WA_LIVE=1 and WA_LIVE_GROUP_ID is set. Someone must send the
text in that group while the test waits (up to 3 minutes).
"""

from __future__ import annotations

import asyncio
import os
import pathlib

import pytest
from homeassistant.core import HomeAssistant, callback
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.wa_bridge.const import CONF_HOST, CONF_TOKEN, DOMAIN
from custom_components.wa_bridge.helpers import normalize_host

HOST = os.environ.get("WA_LIVE_HOST", "ws://127.0.0.1:3009")
TOKEN_FILE = pathlib.Path(os.environ.get("WA_LIVE_TOKEN_FILE", "/tmp/wa-live-token"))
GROUP_ID = os.environ.get("WA_LIVE_GROUP_ID", "")
TEXT = os.environ.get("WA_LIVE_TRIGGER_TEXT", "ping")

pytestmark = pytest.mark.skipif(
    os.environ.get("WA_LIVE") != "1" or not GROUP_ID,
    reason="live trigger test: set WA_LIVE=1 and WA_LIVE_GROUP_ID",
)


@pytest.mark.enable_socket
async def test_live_group_trigger(hass: HomeAssistant):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="WhatsApp Live",
        unique_id=normalize_host(HOST),
        data={CONF_HOST: HOST, CONF_TOKEN: TOKEN_FILE.read_text().strip()},
        version=2,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    fired = asyncio.Event()
    calls = []

    @callback
    def record(call):
        calls.append(call.data)
        fired.set()

    hass.services.async_register("test", "record", record)
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "trigger": {
                    "platform": "wa_bridge",
                    "from_group_id": GROUP_ID,
                    "contains_text": TEXT,
                },
                "action": {
                    "service": "test.record",
                    "data": {
                        "group": "{{ trigger.from_group }}",
                        "body": "{{ trigger.event.body }}",
                        "sender": "{{ trigger.sender }}",
                        "sender_name": "{{ trigger.sender_name }}",
                        "description": "{{ trigger.description }}",
                    },
                },
            }
        },
    )
    await hass.async_block_till_done()
    print(f"\nWaiting up to 3 minutes for '{TEXT}' in group {GROUP_ID} ...")
    await asyncio.wait_for(fired.wait(), timeout=180)
    print(f"Trigger fired: {calls[-1]}")
    assert TEXT.lower() in calls[-1]["body"].lower()

    assert await hass.config_entries.async_unload(entry.entry_id)
