"""Live media test (issue #7): sends real images, videos and GIFs to one group.

Skipped unless WA_LIVE=1, WA_LIVE_GROUP_ID and WA_LIVE_MEDIA_DIR are set.
WA_LIVE_MEDIA_URL (e.g. http://127.0.0.1:8765) serves the same folder for the
media_url cases. Each case must log "Sent media message to <group>".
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
GROUP_ID = os.environ.get("WA_LIVE_GROUP_ID", "").removesuffix("@g.us")
MEDIA_DIR = os.environ.get("WA_LIVE_MEDIA_DIR", "")
MEDIA_URL = os.environ.get("WA_LIVE_MEDIA_URL", "")
# Comma-separated "how:file[:extra]" cases, e.g. "path:test.png,url:test.mp4,path:test.mp4:gif"
CASES = os.environ.get("WA_LIVE_MEDIA_CASES", "")

pytestmark = pytest.mark.skipif(
    os.environ.get("WA_LIVE") != "1" or not GROUP_ID or not MEDIA_DIR or not CASES,
    reason="live media test: set WA_LIVE=1, WA_LIVE_GROUP_ID, WA_LIVE_MEDIA_DIR, WA_LIVE_MEDIA_CASES",
)


@pytest.mark.enable_socket
async def test_live_media(hass: HomeAssistant):
    hass.config.allowlist_external_dirs = {MEDIA_DIR}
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

    results = []
    for index, case in enumerate(CASES.split(","), start=1):
        how, name, *extra = case.split(":")
        data = {
            "group_id": GROUP_ID,
            "message": f"Media test {index}: {name} via media_{how}{' ' + extra[0] if extra else ''}",
        }
        if how == "path":
            data["media_path"] = f"{MEDIA_DIR}/{name}"
        else:
            data["media_url"] = f"{MEDIA_URL}/{name}"
        if extra and extra[0] == "gif":
            data["gif_playback"] = True

        offset = LOG_FILE.stat().st_size
        await hass.services.async_call(DOMAIN, "send_message", data, blocking=True)
        text = ""
        for _ in range(60):
            text = LOG_FILE.read_text(errors="replace")[offset:]
            if "Sent media message to" in text or "Failed to send" in text or "Sent message to" in text:
                break
            await asyncio.sleep(1)
        ok = f"Sent media message to {GROUP_ID}@g.us" in text
        results.append((data["message"], ok, text.strip().splitlines()[-1] if text.strip() else "(no log)"))

    print("\nMEDIA RESULTS:")
    for message, ok, last in results:
        print(f"  {'OK  ' if ok else 'FAIL'} {message} -> {last[:160]}")
    assert all(ok for _, ok, _ in results)

    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.enable_socket
async def test_live_media_not_allowed_sends_nothing(hass: HomeAssistant):
    """A media_path outside allowlist_external_dirs fails and sends nothing."""
    from homeassistant.exceptions import HomeAssistantError

    hass.config.allowlist_external_dirs = set()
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

    offset = LOG_FILE.stat().st_size
    with pytest.raises(HomeAssistantError, match="allowlist_external_dirs"):
        await hass.services.async_call(
            DOMAIN,
            "send_message",
            {"group_id": GROUP_ID, "message": "SHOULD NOT ARRIVE", "media_path": f"{MEDIA_DIR}/test.png"},
            blocking=True,
        )
    await asyncio.sleep(3)
    assert "Received command" not in LOG_FILE.read_text(errors="replace")[offset:]
    print("\nNot-allowed media_path: error raised, nothing sent to the bridge.")

    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.enable_socket
async def test_live_notify_with_media(hass: HomeAssistant):
    """notify.whatsapp sends media too (same loader as send_message)."""
    hass.config.allowlist_external_dirs = {MEDIA_DIR}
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

    offset = LOG_FILE.stat().st_size
    await hass.services.async_call(
        "notify",
        "whatsapp",
        {
            "message": "Media test 7: looping MP4 via notify.whatsapp",
            "data": {"group_id": GROUP_ID, "media_path": f"{MEDIA_DIR}/test.mp4", "gif_playback": True},
        },
        blocking=True,
    )
    for _ in range(30):
        text = LOG_FILE.read_text(errors="replace")[offset:]
        if "Sent media message to" in text:
            break
        await asyncio.sleep(1)
    assert f"Sent media message to {GROUP_ID}@g.us" in text
    print("\nnotify.whatsapp media: sent")

    assert await hass.config_entries.async_unload(entry.entry_id)
