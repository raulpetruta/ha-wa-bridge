"""Live expiration test: sends a disappearing text and a disappearing photo.

Skipped unless WA_LIVE=1 and WA_LIVE_GROUP_ID are set. Sends two messages
with expiration=86400 to that group. Requires sockets to 127.0.0.1 allowed.
"""
import asyncio
import os
import pathlib

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.wa_bridge.const import DOMAIN
from custom_components.wa_bridge.helpers import normalize_host
from homeassistant.const import CONF_HOST, CONF_TOKEN

HOST = os.environ.get("WA_LIVE_HOST", "ws://127.0.0.1:3009")
TOKEN_FILE = pathlib.Path(os.environ.get("WA_LIVE_TOKEN_FILE", "/tmp/wa-live-token"))
LOG_FILE = pathlib.Path(os.environ.get("WA_LIVE_LOG", "/tmp/wa-live-bridge.log"))
GROUP_ID = os.environ.get("WA_LIVE_GROUP_ID", "").removesuffix("@g.us")
PNG_PATH = os.environ.get("WA_LIVE_PNG", "/tmp/live-expiration.png")

pytestmark = pytest.mark.skipif(
    os.environ.get("WA_LIVE") != "1" or not GROUP_ID,
    reason="live expiration test: set WA_LIVE=1 and WA_LIVE_GROUP_ID",
)


def _make_png(path: str) -> None:
    import qrcode

    qrcode.make("expiration-test").save(path)


async def _wait_for_log(offset: int, needle: str) -> str:
    for _ in range(30):
        text = LOG_FILE.read_text(errors="replace")[offset:]
        if needle in text:
            return text
        await asyncio.sleep(1)
    pytest.fail(f"bridge log never showed {needle!r}:\n{text[-2000:]}")


@pytest.mark.enable_socket
async def test_live_expiration(hass: HomeAssistant):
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

    _make_png(PNG_PATH)
    hass.config.allowlist_external_dirs.add(os.path.dirname(os.path.realpath(PNG_PATH)))

    offset = LOG_FILE.stat().st_size
    await hass.services.async_call(
        DOMAIN,
        "send_message",
        {
            "group_id": GROUP_ID,
            "message": "disappearing test (24h)",
            "expiration": 86400,
        },
        blocking=True,
    )
    await _wait_for_log(offset, f"Sent message to {GROUP_ID}@g.us")

    offset = LOG_FILE.stat().st_size
    await hass.services.async_call(
        DOMAIN,
        "send_message",
        {
            "group_id": GROUP_ID,
            "message": "disappearing photo (24h)",
            "media_path": PNG_PATH,
            "expiration": 86400,
        },
        blocking=True,
    )
    await _wait_for_log(offset, f"Sent media message to {GROUP_ID}@g.us")

    assert await hass.config_entries.async_unload(entry.entry_id)
