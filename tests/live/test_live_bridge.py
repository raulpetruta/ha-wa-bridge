"""Live end-to-end test against a real bridge process and WhatsApp session.

Skipped unless WA_LIVE=1. Requires:
  - a real bridge running (node index.js with the local baileys_auth session)
    reachable at WA_LIVE_HOST (default ws://127.0.0.1:3009)
  - the bridge API token in /tmp/wa-live-token
  - sockets to 127.0.0.1 allowed: run pytest with --allow-hosts=127.0.0.1
"""

from __future__ import annotations

import asyncio
import os
import pathlib

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.wa_bridge.const import (
    ATTR_CONFIG_ENTRY_ID,
    CONF_HOST,
    CONF_TOKEN,
    DOMAIN,
    EVENT_GROUPS_RECEIVED,
)
from custom_components.wa_bridge.helpers import normalize_host

HOST = os.environ.get("WA_LIVE_HOST", "ws://127.0.0.1:3009")
TOKEN_FILE = pathlib.Path(os.environ.get("WA_LIVE_TOKEN_FILE", "/tmp/wa-live-token"))

pytestmark = pytest.mark.skipif(
    os.environ.get("WA_LIVE") != "1",
    reason="live bridge test: set WA_LIVE=1 with a real bridge running",
)


@pytest.mark.enable_socket
async def test_live_get_groups(hass: HomeAssistant):
    """get_groups returns the real group list and still fires the event."""
    token = TOKEN_FILE.read_text().strip()
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="WhatsApp Live",
        unique_id=normalize_host(HOST),
        data={CONF_HOST: HOST, CONF_TOKEN: token},
        version=2,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    bridge = hass.data[DOMAIN][entry.entry_id]
    # Real WhatsAppBridge, not the FakeBridge test double.
    assert type(bridge).__name__ == "WhatsAppBridge"

    events = []
    hass.bus.async_listen(EVENT_GROUPS_RECEIVED, lambda event: events.append(event))

    # WhatsApp may still be initializing; retry until ready (up to 3 minutes).
    result = None
    last_error = None
    for _ in range(180):
        try:
            result = await hass.services.async_call(
                DOMAIN, "get_groups", {}, blocking=True, return_response=True
            )
            break
        except HomeAssistantError as err:
            last_error = err
            await asyncio.sleep(1)
    if result is None:
        pytest.fail(f"get_groups never succeeded: {last_error}")

    groups = result["groups"]
    assert groups, "bridge returned an empty group list"
    assert all(group.get("id") and group.get("name") for group in groups)

    await hass.async_block_till_done()
    assert events, "whatsapp_groups_received event did not fire"
    event = events[-1]
    assert event.data[ATTR_CONFIG_ENTRY_ID] == entry.entry_id
    assert len(event.data["groups"]) == len(groups)

    print("\nLIVE groups:")
    for group in groups:
        print(f"  {group['name']}: {group['id']}")

    assert await hass.config_entries.async_unload(entry.entry_id)
