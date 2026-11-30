"""Live check for issue #15: the QR code shows up as a Home Assistant notification.

Skipped unless WA_LIVE_QR=1. Needs an UNLINKED bridge (fresh WA_DATA_PATH) at
WA_LIVE_QR_HOST. Saves the notification's QR image to /tmp/wa-ha-qr.png.
"""

from __future__ import annotations

import asyncio
import base64
import os
import pathlib
import re

import pytest
from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.wa_bridge.const import CONF_HOST, CONF_TOKEN, DOMAIN
from custom_components.wa_bridge.helpers import normalize_host

HOST = os.environ.get("WA_LIVE_QR_HOST", "ws://127.0.0.1:3012")
TOKEN_FILE = pathlib.Path(os.environ.get("WA_LIVE_TOKEN_FILE", "/tmp/wa-live-token"))
OUT = pathlib.Path("/tmp/wa-ha-qr.png")

pytestmark = pytest.mark.skipif(
    os.environ.get("WA_LIVE_QR") != "1",
    reason="live QR test: set WA_LIVE_QR=1 with an unlinked bridge running",
)


@pytest.mark.enable_socket
async def test_live_qr_notification(hass: HomeAssistant):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="WhatsApp",
        unique_id=normalize_host(HOST),
        data={CONF_HOST: HOST, CONF_TOKEN: TOKEN_FILE.read_text().strip()},
        version=2,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    notification_id = f"whatsapp_qr_{entry.entry_id}"
    notification = None
    for _ in range(60):
        notification = persistent_notification._async_get_or_create_notifications(hass).get(notification_id)
        if notification:
            break
        await asyncio.sleep(1)
    assert notification, "no QR notification appeared"

    print(f"\nTITLE: {notification['title']}")
    match = re.search(r"data:image/png;base64,([A-Za-z0-9+/=]+)", notification["message"])
    assert match, "notification has no QR image"
    OUT.write_bytes(base64.b64decode(match.group(1)))
    print(f"QR image saved to {OUT}")

    assert await hass.config_entries.async_unload(entry.entry_id)
