"""Live check for issue #16: templated values arrive as numbers.

Home Assistant renders templates like '{{ states("input_text.group") }}' to
native types, so a group id becomes a Python int. Skipped unless WA_LIVE=1
and WA_LIVE_GROUP_ID is set. Sends one message to that group.
"""

from __future__ import annotations

import asyncio
import os
import pathlib

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.script import Script
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.wa_bridge.const import CONF_HOST, CONF_TOKEN, DOMAIN
from custom_components.wa_bridge.helpers import normalize_host

HOST = os.environ.get("WA_LIVE_HOST", "ws://127.0.0.1:3009")
TOKEN_FILE = pathlib.Path(os.environ.get("WA_LIVE_TOKEN_FILE", "/tmp/wa-live-token"))
LOG_FILE = pathlib.Path(os.environ.get("WA_LIVE_LOG", "/tmp/wa-live-bridge.log"))
GROUP_ID = os.environ.get("WA_LIVE_GROUP_ID", "").removesuffix("@g.us")

pytestmark = pytest.mark.skipif(
    os.environ.get("WA_LIVE") != "1" or not GROUP_ID,
    reason="live template test: set WA_LIVE=1 and WA_LIVE_GROUP_ID",
)


@pytest.mark.enable_socket
async def test_live_templated_group_id(hass: HomeAssistant):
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
    await asyncio.sleep(3)

    hass.states.async_set("input_text.test_group", GROUP_ID)
    offset = LOG_FILE.stat().st_size
    # Same path an automation takes: a templated service call.
    script = Script(
        hass,
        cv.SCRIPT_SCHEMA([
            {
                "action": f"{DOMAIN}.send_message",
                "data": {
                    "group_id": "{{ states('input_text.test_group') }}",
                    "message": "Test from Home Assistant (templated group ID)",
                },
            }
        ]),
        "live template test",
        DOMAIN,
    )
    await script.async_run(context=None)

    for _ in range(20):
        text = LOG_FILE.read_text(errors="replace")[offset:]
        if "Sent message to" in text or "Failed to send" in text:
            break
        await asyncio.sleep(1)
    print("\nBRIDGE LOG:\n" + text)
    assert f"Sent message to {GROUP_ID}@g.us" in text

    assert await hass.config_entries.async_unload(entry.entry_id)
