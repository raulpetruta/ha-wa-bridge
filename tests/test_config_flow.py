"""Config flow tests: multi-entry titles, duplicate hosts, legacy migration, reauth."""

from __future__ import annotations

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.wa_bridge.const import (
    CONF_HOST,
    CONF_NAME,
    CONF_TOKEN,
    DEFAULT_HOST,
    DOMAIN,
)
from custom_components.wa_bridge.helpers import normalize_host

TOKEN = "0123456789abcdef"
HOST1 = "ws://localhost:3000"
HOST2 = "ws://localhost:3001"


async def _init_user_flow(hass: HomeAssistant):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] == "form"
    assert result["step_id"] == "user"
    return result


async def test_first_entry_gets_default_title(hass: HomeAssistant, mock_verify_connection, fake_bridges):
    """The first bridge is titled 'WhatsApp'."""
    await _init_user_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        hass.config_entries.flow.async_progress()[0]["flow_id"],
        {CONF_HOST: HOST1, CONF_TOKEN: TOKEN},
    )
    assert result["type"] == "create_entry"
    assert result["title"] == "WhatsApp"
    assert result["data"] == {CONF_HOST: HOST1, CONF_TOKEN: TOKEN}


async def test_second_entry_numbered_and_custom_name(
    hass: HomeAssistant, mock_verify_connection, fake_bridges
):
    """A second bridge defaults to 'WhatsApp 2' and honors a custom name."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="WhatsApp",
        unique_id=normalize_host(HOST1),
        data={CONF_HOST: HOST1, CONF_TOKEN: TOKEN},
    )
    entry.add_to_hass(hass)

    await _init_user_flow(hass)
    flow_id = hass.config_entries.flow.async_progress()[0]["flow_id"]
    result = await hass.config_entries.flow.async_configure(
        flow_id,
        {CONF_HOST: HOST2, CONF_TOKEN: TOKEN},
    )
    assert result["type"] == "create_entry"
    assert result["title"] == "WhatsApp 2"

    await _init_user_flow(hass)
    flow_id = hass.config_entries.flow.async_progress()[0]["flow_id"]
    result = await hass.config_entries.flow.async_configure(
        flow_id,
        {CONF_NAME: "Kitchen phone", CONF_HOST: "ws://10.0.0.5:3000", CONF_TOKEN: TOKEN},
    )
    assert result["type"] == "create_entry"
    assert result["title"] == "Kitchen phone"


@pytest.mark.parametrize(
    "host",
    [
        HOST1,
        f"{HOST1}/",
        "  ws://localhost:3000  ",
        "WS://LOCALHOST:3000",
    ],
)
async def test_same_host_aborts(hass: HomeAssistant, mock_verify_connection, host: str):
    """Adding the same bridge twice aborts, regardless of case or trailing slash."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="WhatsApp",
        unique_id=normalize_host(HOST1),
        data={CONF_HOST: HOST1, CONF_TOKEN: TOKEN},
    )
    entry.add_to_hass(hass)

    await _init_user_flow(hass)
    flow_id = hass.config_entries.flow.async_progress()[0]["flow_id"]
    result = await hass.config_entries.flow.async_configure(
        flow_id,
        {CONF_HOST: host, CONF_TOKEN: TOKEN},
    )
    assert result["type"] == "abort"
    assert result["reason"] == "already_configured"


async def test_legacy_entry_unique_id_migrates_and_blocks_duplicate(
    hass: HomeAssistant, mock_verify_connection, fake_bridges
):
    """A pre-3.2 entry (unique_id 'wa_bridge') is moved to the host unique_id."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="WhatsApp",
        unique_id=DOMAIN,
        data={CONF_HOST: HOST1, CONF_TOKEN: TOKEN},
        version=2,
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.unique_id == normalize_host(HOST1)

    await _init_user_flow(hass)
    flow_id = hass.config_entries.flow.async_progress()[0]["flow_id"]
    result = await hass.config_entries.flow.async_configure(
        flow_id,
        {CONF_HOST: HOST1, CONF_TOKEN: TOKEN},
    )
    assert result["type"] == "abort"
    assert result["reason"] == "already_configured"


async def test_reauth_updates_token_and_keeps_options(
    hass: HomeAssistant, mock_verify_connection, fake_bridges
):
    """Reauth stores the new host+token and leaves entry options untouched."""
    options = {"targets": [{"id": "t1", "name": "Me", "number": "40741111111"}]}
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="WhatsApp",
        unique_id=normalize_host(HOST1),
        data={CONF_HOST: HOST1, CONF_TOKEN: "old-token-old-token"},
        options=options,
        version=2,
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_REAUTH, "entry_id": entry.entry_id},
        data=entry.data,
    )
    assert result["type"] == "form"
    assert result["step_id"] == "reauth_confirm"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: HOST1, CONF_TOKEN: TOKEN},
    )
    assert result["type"] == "abort"
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_TOKEN] == TOKEN
    assert entry.data[CONF_HOST] == HOST1
    assert dict(entry.options) == options
