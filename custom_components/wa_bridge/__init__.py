"""The WhatsApp Integration integration."""
from __future__ import annotations

import asyncio
import logging

import qrcode
import io
import base64
import aiohttp
import mimetypes
import os
from urllib.parse import urlparse

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service import async_set_service_schema
from homeassistant.helpers.typing import ConfigType
from homeassistant.components import persistent_notification

from .const import (
    ATTR_CONFIG_ENTRY_ID,
    ATTR_INSTANCE,
    CONF_GROUP,
    CONF_GROUP_ID,
    CONF_HOST,
    CONF_NUMBER,
    CONF_TOKEN,
    DEFAULT_HOST,
    DEFAULT_NAME,
    DOMAIN,
    EVENT_GROUPS_RECEIVED,
    EVENT_MESSAGE_RECEIVED,
    EVENT_POLL_VOTE_RECEIVED,
    NOTIFY_SERVICE_NAME,
    SERVICE_GET_GROUPS,
    SERVICE_SEND_BROADCAST,
    SERVICE_SEND_EVENT,
    SERVICE_SEND_MESSAGE,
    SERVICE_SEND_POLL,
    SERVICE_SET_GROUP_PICTURE,
    SERVICE_SET_GROUP_SUBJECT,
)
from .client import WhatsAppBridge
from .helpers import normalize_host
from .notify_targets import (
    destination_from_target,
    format_notify_message,
    normalize_phone_number,
    normalize_text,
)

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.NOTIFY]

NOTIFY_DOMAIN = "notify"
NOTIFY_CALL_SCHEMA = vol.Schema(
    {
        vol.Required("message"): cv.string,
        vol.Optional("title"): cv.string,
        vol.Optional("target"): vol.All(cv.ensure_list, [vol.Coerce(str)]),
        vol.Optional("data"): dict,
    }
)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


def _resolve_bridge(hass: HomeAssistant, entry_id: object | None) -> WhatsAppBridge:
    """Return the bridge for a service call.

    With an explicit config entry id, that entry's bridge is used and an error
    is raised when it is unknown or not loaded. Without one, the first loaded
    entry (in configuration order) is used, which keeps single-bridge setups
    working unchanged.
    """
    bridges: dict[str, WhatsAppBridge] = hass.data.get(DOMAIN) or {}
    entry_id = normalize_text(entry_id)

    if entry_id:
        bridge = bridges.get(entry_id)
        if bridge is not None:
            return bridge
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is None or entry.domain != DOMAIN:
            raise ServiceValidationError(
                f"No WhatsApp Bridge config entry with id {entry_id} exists"
            )
        raise ServiceValidationError(
            f"WhatsApp Bridge '{entry.title}' ({entry_id}) is not loaded"
        )

    for entry in hass.config_entries.async_entries(DOMAIN):
        bridge = bridges.get(entry.entry_id)
        if bridge is not None:
            return bridge

    raise ServiceValidationError("No WhatsApp Bridge is loaded")


async def _get_media_data(hass: HomeAssistant, media_url, media_path):
    """Retrieve media data from URL or path."""
    data = None
    mimetype = None
    filename = None

    if media_url:
        try:
            session = async_get_clientsession(hass)
            async with asyncio.timeout(60):
                async with session.get(media_url) as response:
                    response.raise_for_status()
                    content = await response.read()
                    data = base64.b64encode(content).decode('utf-8')
                    url_path = urlparse(media_url).path
                    mimetype = response.headers.get('Content-Type') or mimetypes.guess_type(url_path)[0]
                    filename = os.path.basename(url_path)
        except Exception as e:
            _LOGGER.error("Failed to fetch media from URL %s: %s", media_url, e)
            raise HomeAssistantError(f"Could not download media from {media_url}: {e}") from e

    elif media_path:
        if not hass.config.is_allowed_path(media_path):
            _LOGGER.error("Media path %s is not allowed", media_path)
            raise HomeAssistantError(
                f"Media path {media_path} is not allowed. "
                "Add its folder to allowlist_external_dirs in configuration.yaml."
            )
        try:
            def read_file():
                with open(media_path, "rb") as f:
                    return f.read()

            content = await hass.async_add_executor_job(read_file)
            data = base64.b64encode(content).decode('utf-8')
            mimetype = mimetypes.guess_type(media_path)[0]
            filename = os.path.basename(media_path)
        except Exception as e:
            _LOGGER.error("Failed to read media from path %s: %s", media_path, e)
            raise HomeAssistantError(f"Could not read media file {media_path}: {e}") from e

    if data:
        return {
            "mimetype": mimetype or "application/octet-stream",
            "data": data,
            "filename": filename or "media"
        }
    return None


_EXPIRATIONS = {"86400": 86400, "604800": 604800, "7776000": 7776000}


def _async_register_services(hass: HomeAssistant) -> None:
    """Register the wa_bridge.* services once for all config entries."""

    def bridge_for(call: ServiceCall) -> WhatsAppBridge:
        return _resolve_bridge(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))

    async def handle_send_message(call: ServiceCall):
        bridge = bridge_for(call)
        number = call.data.get("number")
        group = call.data.get("group")
        group_id = call.data.get("group_id")
        message = call.data.get("message")
        media_url = call.data.get("media_url")
        media_path = call.data.get("media_path")

        expiration = call.data.get("expiration")
        if "expiration" in call.data:
            # The HA select selector returns strings. Keep the wire format numeric.
            if isinstance(expiration, str):
                expiration = _EXPIRATIONS.get(expiration)
            if type(expiration) is not int or expiration not in _EXPIRATIONS.values():
                raise ServiceValidationError("expiration must be 86400, 604800 or 7776000 seconds")

        media = await _get_media_data(hass, media_url, media_path)
        if media and call.data.get("gif_playback"):
            media["gif_playback"] = True
        mentions = call.data.get("mentions")

        await bridge.send_message(
            number, message, group, group_id, media, mentions, expiration=expiration
        )

    async def handle_send_broadcast(call: ServiceCall):
        bridge = bridge_for(call)
        targets = call.data.get("targets", [])
        message = call.data.get("message")
        media_url = call.data.get("media_url")
        media_path = call.data.get("media_path")

        # Ensure targets is a list
        if not isinstance(targets, list):
            _LOGGER.error("Targets must be a list")
            return

        media = await _get_media_data(hass, media_url, media_path)

        await bridge.send_broadcast(targets, message, media)

    async def handle_send_poll(call: ServiceCall):
        bridge = bridge_for(call)
        number = call.data.get("number")
        group_name = call.data.get("group")
        group_id = call.data.get("group_id")
        message = call.data.get("message")
        options = call.data.get("options")
        allow_multiple_answers = call.data.get("allow_multiple_answers", False)

        if message is None or not str(message).strip():
            raise ServiceValidationError("A poll needs a question in `message`.")
        message = str(message)

        if not isinstance(options, list):
            options = []
        valid_options = [str(o) for o in options if o is not None and str(o).strip()]
        if len(valid_options) < 2:
            raise ServiceValidationError("A poll needs at least two options.")

        await bridge.send_poll(number, group_name, message, valid_options, allow_multiple_answers, group_id)

    async def handle_send_event(call: ServiceCall):
        bridge = bridge_for(call)
        number = call.data.get("number")
        group = call.data.get("group")
        group_id = call.data.get("group_id")
        name = call.data.get("name")
        description = call.data.get("description")
        location = call.data.get("location")
        start_time = call.data.get("start_time")
        end_time = call.data.get("end_time")
        call_type = call.data.get("call_type")

        await bridge.send_event(number, group, group_id, name, description, location, start_time, end_time, call_type)

    async def handle_get_groups(call: ServiceCall):
        groups = await bridge_for(call).get_groups()
        return {
            "groups": [
                {"id": group.get("id"), "name": group.get("name")}
                for group in groups or []
            ]
        }

    async def handle_set_group_subject(call: ServiceCall):
        bridge = bridge_for(call)
        group_id = call.data.get("group_id")
        subject = call.data.get("subject")

        if not group_id or not subject:
            _LOGGER.error("group_id and subject are required for set_group_subject")
            return

        await bridge.set_group_subject(group_id, subject)

    async def handle_set_group_picture(call: ServiceCall):
        bridge = bridge_for(call)
        group_id = call.data.get("group_id")
        media_url = call.data.get("media_url")
        media_path = call.data.get("media_path")

        if not group_id:
            _LOGGER.error("group_id is required for set_group_picture")
            return

        media = await _get_media_data(hass, media_url, media_path)
        if not media:
            _LOGGER.error("No valid media provided for set_group_picture")
            return

        await bridge.set_group_picture(group_id, media)

    for name, handler in (
        (SERVICE_SEND_MESSAGE, handle_send_message),
        (SERVICE_SEND_BROADCAST, handle_send_broadcast),
        (SERVICE_SEND_POLL, handle_send_poll),
        (SERVICE_SEND_EVENT, handle_send_event),
        (SERVICE_SET_GROUP_SUBJECT, handle_set_group_subject),
        (SERVICE_SET_GROUP_PICTURE, handle_set_group_picture),
    ):
        hass.services.async_register(DOMAIN, name, handler)

    # get_groups also returns its result so the response is visible in
    # Developer tools and usable as a response_variable in scripts.
    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_GROUPS,
        handle_get_groups,
        supports_response=SupportsResponse.OPTIONAL,
    )


def _async_register_notify_service(hass: HomeAssistant) -> None:
    """Register the legacy notify.whatsapp service once for all entries."""

    async def handle_notify(call: ServiceCall) -> None:
        """Send a message through the standard notify.whatsapp service."""
        extra = call.data.get("data") or {}
        active_bridge = _resolve_bridge(hass, extra.get(ATTR_CONFIG_ENTRY_ID))

        message = format_notify_message(call.data.get("message", ""), call.data.get("title"))
        media = await _get_media_data(hass, extra.get("media_url"), extra.get("media_path"))
        if media and extra.get("gif_playback"):
            media["gif_playback"] = True
        number = normalize_phone_number(extra.get(CONF_NUMBER))
        group = normalize_text(extra.get(CONF_GROUP)) or None
        group_id = normalize_text(extra.get(CONF_GROUP_ID)) or None
        number = number if number.isdigit() else None

        destinations: list[tuple[str | None, str | None, str | None]] = []
        if number or group or group_id:
            destinations.append((number, group, group_id))
        else:
            for item in call.data.get("target") or []:
                parsed = destination_from_target(item)
                if any(parsed):
                    destinations.append(parsed)

        if not destinations:
            _LOGGER.error(
                "notify.whatsapp requires a target, or data.number, data.group, or data.group_id"
            )
            return

        for dest_number, dest_group, dest_group_id in destinations:
            await active_bridge.send_message(
                dest_number, message, dest_group, dest_group_id, media
            )

    hass.services.async_register(
        NOTIFY_DOMAIN,
        NOTIFY_SERVICE_NAME,
        handle_notify,
        schema=NOTIFY_CALL_SCHEMA,
    )
    async_set_service_schema(
        hass,
        NOTIFY_DOMAIN,
        NOTIFY_SERVICE_NAME,
        {
            "name": "Send WhatsApp notification",
            "description": (
                "Send a WhatsApp message. Use target for a phone number or group name, "
                "or data.number, data.group, or data.group_id. With more than one "
                "bridge, set data.config_entry_id to choose which one sends it."
            ),
            "fields": {
                "message": {
                    "name": "Message",
                    "description": "Notification message.",
                    "required": True,
                    "selector": {"text": None},
                },
                "title": {
                    "name": "Title",
                    "description": "Optional title, sent as the first line.",
                    "selector": {"text": None},
                },
                "target": {
                    "name": "Target",
                    "description": "Phone number (country code, no +) or group name. A list sends to each.",
                    "selector": {"text": {"multiple": True}},
                    "example": "40741234567",
                },
                "data": {
                    "name": "Data",
                    "description": (
                        "Optional number, group, group_id, media_url, media_path, or "
                        "config_entry_id (defaults to the first WhatsApp Bridge)."
                    ),
                    "selector": {"object": None},
                    "example": '{"group_id": "120363012345678901"}',
                },
            },
        },
    )


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the WhatsApp Integration component."""
    hass.data.setdefault(DOMAIN, {})
    # Services are registered once and resolve the bridge per call, so several
    # config entries (one per WhatsApp number) can share them.
    _async_register_services(hass)
    return True

async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Migrate an old config entry to the current version."""
    _LOGGER.debug(
        "Migrating WhatsApp Bridge config entry %s from version %s",
        entry.entry_id,
        entry.version,
    )

    if entry.version > 2:
        # Downgrades are not supported; keep the entry untouched so the user
        # can fix the installation instead of losing their configuration.
        _LOGGER.error(
            "Config entry %s has version %s, which is newer than this integration supports",
            entry.entry_id,
            entry.version,
        )
        return False

    if entry.version == 1:
        # 3.0.0 entries only stored the host. Version 2 requires the shared
        # secret; async_setup_entry raises ConfigEntryAuthFailed so the user is
        # sent through reauth to supply the API token.
        hass.config_entries.async_update_entry(entry, version=2)
        _LOGGER.info(
            "Migrated WhatsApp Bridge config entry %s to version 2", entry.entry_id
        )

    return True


def _async_update_legacy_unique_id(hass: HomeAssistant, entry: ConfigEntry, host: str) -> None:
    """Move single-instance entries (unique_id == DOMAIN) to a per-host unique_id.

    Entry ids, devices and entities are unaffected; only the duplicate check of
    the config flow changes. Skipped when another entry already owns the id.
    """
    if entry.unique_id != DOMAIN:
        return
    new_unique_id = normalize_host(host)
    if not new_unique_id:
        return
    for other in hass.config_entries.async_entries(DOMAIN):
        if other.entry_id != entry.entry_id and other.unique_id == new_unique_id:
            return
    hass.config_entries.async_update_entry(entry, unique_id=new_unique_id)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up WhatsApp Integration from a config entry."""
    host = str(entry.data.get(CONF_HOST) or DEFAULT_HOST).strip()
    _async_update_legacy_unique_id(hass, entry, host)

    # Trim like the bridge does and treat whitespace-only tokens as missing.
    token = str(entry.data.get(CONF_TOKEN) or "").strip()
    if not token:
        # Triggers the reauth flow instead of failing silently.
        raise ConfigEntryAuthFailed(
            "The WhatsApp Bridge API token is missing; re-authentication is required"
        )

    hass.data.setdefault(DOMAIN, {})

    def _async_start_reauth() -> None:
        """Ask for a new API token after the bridge rejected the saved one."""
        _LOGGER.warning("WhatsApp Bridge rejected the saved API token")
        entry.async_start_reauth(hass)

    bridge = WhatsAppBridge(hass, host, token, _async_start_reauth)
    hass.data[DOMAIN][entry.entry_id] = bridge

    # One device per bridge, so device triggers are available even before any
    # notify target exists. Matches the DeviceInfo used by the notify entities.
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title or DEFAULT_NAME,
        manufacturer="ha-wa-bridge",
        model="WhatsApp Bridge",
    )

    def _event_data(payload) -> dict:
        """Tag event data with the bridge it came from."""
        data = dict(payload) if isinstance(payload, dict) else {}
        data[ATTR_CONFIG_ENTRY_ID] = entry.entry_id
        data[ATTR_INSTANCE] = entry.title
        return data

    async def bridge_event_callback(msg):
        """Handle incoming messages from the bridge."""
        if msg['type'] == 'message':
            # Fire HA Event
            hass.bus.async_fire(EVENT_MESSAGE_RECEIVED, _event_data(msg.get('data', {})))

        elif msg['type'] == 'poll_vote':
            # Fire HA Event for poll vote
            hass.bus.async_fire(EVENT_POLL_VOTE_RECEIVED, _event_data(msg.get('data', {})))

        elif msg['type'] == 'get_groups_response':
            # Fire HA Event with the list of groups
            groups = msg.get('data', [])
            hass.bus.async_fire(EVENT_GROUPS_RECEIVED, _event_data({"groups": groups}))

        elif msg['type'] == 'qr':
             # Generate QR Code Image
            try:
                qr_data = msg['data']
                def _render_qr() -> str:
                    img = qrcode.make(qr_data)
                    buffered = io.BytesIO()
                    img.save(buffered, format="PNG")
                    return base64.b64encode(buffered.getvalue()).decode()

                img_str = await hass.async_add_executor_job(_render_qr)

                # Create Persistent Notification
                notification_id = f"whatsapp_qr_{entry.entry_id}"
                message = (
                    f"Please scan the QR code to link your WhatsApp account "
                    f"to **{entry.title or DEFAULT_NAME}** ({host}).\n\n"
                    f"![QR Code](data:image/png;base64,{img_str})"
                )
                persistent_notification.async_create(
                    hass,
                    message,
                    f"WhatsApp Authentication: {entry.title or DEFAULT_NAME}",
                    notification_id,
                )
            except Exception as e:
                _LOGGER.error("Failed to generate QR notification: %s", e)

        elif msg['type'] == 'status':
             status = msg.get('status')
             _LOGGER.info("Bridge Status (%s): %s", entry.title, status)

             if status == 'authenticated' or status == 'ready':
                 notification_id = f"whatsapp_qr_{entry.entry_id}"
                 persistent_notification.async_dismiss(hass, notification_id)

        elif msg['type'] == 'command_error':
            _LOGGER.error(
                "WhatsApp Bridge (%s) could not run %s: %s",
                entry.title,
                msg.get("command"),
                msg.get("error"),
            )

    entry.async_create_background_task(
        hass,
        bridge.start(bridge_event_callback),
        f"whatsapp_bridge_connect_{entry.entry_id}",
    )

    if not hass.services.has_service(NOTIFY_DOMAIN, NOTIFY_SERVICE_NAME):
        _async_register_notify_service(hass)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True



async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if not unload_ok:
        return False

    bridge = hass.data[DOMAIN].pop(entry.entry_id, None)
    if bridge is not None:
        await bridge.stop()

    # The wa_bridge.* services stay registered (they raise a clear error when
    # no bridge is loaded); the legacy notify service goes with the last entry.
    if not hass.data[DOMAIN] and hass.services.has_service(NOTIFY_DOMAIN, NOTIFY_SERVICE_NAME):
        hass.services.async_remove(NOTIFY_DOMAIN, NOTIFY_SERVICE_NAME)

    return True
