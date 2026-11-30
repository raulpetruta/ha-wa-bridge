"""Live send test: sends real WhatsApp messages to one group.

Skipped unless WA_LIVE=1 and WA_LIVE_GROUP_NAME / WA_LIVE_GROUP_ID are set.
Checks the bridge log (WA_LIVE_LOG) for the "Sent message to <id>" line.
"""

from __future__ import annotations

import asyncio
import os
import pathlib

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.wa_bridge.const import CONF_HOST, CONF_TOKEN, DOMAIN
from custom_components.wa_bridge.helpers import normalize_host

HOST = os.environ.get("WA_LIVE_HOST", "ws://127.0.0.1:3009")
TOKEN_FILE = pathlib.Path(os.environ.get("WA_LIVE_TOKEN_FILE", "/tmp/wa-live-token"))
LOG_FILE = pathlib.Path(os.environ.get("WA_LIVE_LOG", "/tmp/wa-live-bridge.log"))
GROUP_NAME = os.environ.get("WA_LIVE_GROUP_NAME", "")
GROUP_ID = os.environ.get("WA_LIVE_GROUP_ID", "")

pytestmark = pytest.mark.skipif(
    os.environ.get("WA_LIVE") != "1" or not GROUP_NAME or not GROUP_ID,
    reason="live send test: set WA_LIVE=1, WA_LIVE_GROUP_NAME and WA_LIVE_GROUP_ID",
)


async def _wait_for_log(offset: int, needle: str) -> str:
    for _ in range(30):
        text = LOG_FILE.read_text(errors="replace")[offset:]
        if needle in text:
            return text
        await asyncio.sleep(1)
    pytest.fail(f"bridge log never showed {needle!r}:\n{text[-2000:]}")


@pytest.mark.enable_socket
async def test_live_send_to_group(hass: HomeAssistant):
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

    sent_to = f"Sent message to {GROUP_ID.removesuffix('@g.us')}@g.us"

    # Issue #37: a group *name* put in group_id must still reach the group.
    offset = LOG_FILE.stat().st_size
    await hass.services.async_call(
        DOMAIN,
        "send_message",
        {"group_id": GROUP_NAME, "message": "Test 1/2 from Home Assistant (group name in group_id)"},
        blocking=True,
    )
    await _wait_for_log(offset, sent_to)

    offset = LOG_FILE.stat().st_size
    await hass.services.async_call(
        DOMAIN,
        "send_message",
        {"group_id": GROUP_ID.removesuffix("@g.us"), "message": "Test 2/2 from Home Assistant (group ID)"},
        blocking=True,
    )
    await _wait_for_log(offset, sent_to)

    assert await hass.config_entries.async_unload(entry.entry_id)
