import voluptuous as vol
from homeassistant.components.device_automation import DEVICE_TRIGGER_BASE_SCHEMA
from homeassistant.const import CONF_DEVICE_ID, CONF_DOMAIN, CONF_PLATFORM, CONF_TYPE
from homeassistant.core import HomeAssistant, CALLBACK_TYPE
from homeassistant.helpers import device_registry as dr, trigger
from homeassistant.helpers.typing import ConfigType

from .const import ATTR_CONFIG_ENTRY_ID, DOMAIN, EVENT_MESSAGE_RECEIVED

TRIGGER_TYPES = {"message_received"}

# DEVICE_TRIGGER_BASE_SCHEMA adds platform, domain, device_id and metadata, so
# saved device triggers (which always carry device_id) validate.
TRIGGER_SCHEMA = DEVICE_TRIGGER_BASE_SCHEMA.extend(
    {
        vol.Required(CONF_TYPE): vol.In(TRIGGER_TYPES),
        vol.Optional("from_number"): str,
        vol.Optional("from_group"): str,
        vol.Optional("contains_text"): str,
    }
)

async def async_get_triggers(hass: HomeAssistant, device_id: str) -> list[dict]:
    """List device triggers for WhatsApp Integration."""
    return [
        {
            CONF_PLATFORM: "device",
            CONF_DOMAIN: DOMAIN,
            CONF_TYPE: "message_received",
            CONF_DEVICE_ID: device_id,
        }
    ]


def _device_entry_ids(hass: HomeAssistant, device_id: str | None) -> set[str]:
    """Return the WhatsApp Bridge config entries the device belongs to."""
    if not device_id:
        return set()
    device = dr.async_get(hass).async_get(device_id)
    if device is None:
        return set()
    return {
        entry_id
        for entry_id in device.config_entries
        if (entry := hass.config_entries.async_get_entry(entry_id)) is not None
        and entry.domain == DOMAIN
    }


async def async_attach_trigger(
    hass: HomeAssistant,
    config: ConfigType,
    action: trigger.TriggerActionType,
    automation_info: trigger.TriggerInfo,
) -> CALLBACK_TYPE:
    """Attach a trigger."""
    # Each bridge is its own device; only react to messages from this device's
    # bridge. Resolved once: device <-> entry links don't change at runtime.
    entry_ids = _device_entry_ids(hass, config.get(CONF_DEVICE_ID))

    async def event_listener(event):
        """Handle the event."""
        data = event.data

        # Only messages from this device's bridge. Events without the field
        # (fired by something else) are accepted, as before.
        source_entry = data.get(ATTR_CONFIG_ENTRY_ID)
        if entry_ids and source_entry and source_entry not in entry_ids:
            return

        # Check from_number
        if "from_number" in config:
            if data.get("from") != config["from_number"] and data.get("from") != f"{config['from_number']}@c.us":
                 return

        # Check from_group
        if "from_group" in config:
            if not data.get("isGroup", False):
                return
            if (data.get("chatName") or "").lower() != config["from_group"].lower():
                return

        # Check contains_text
        if "contains_text" in config:
            if config["contains_text"].lower() not in (data.get("body") or "").lower():
                return

        await action(
            {
                "trigger": {
                    **(automation_info.get("trigger_data") or {}),
                    "platform": "device",
                    "domain": DOMAIN,
                    "device_id": config.get(CONF_DEVICE_ID),
                    "type": config[CONF_TYPE],
                    "event": data,
                    ATTR_CONFIG_ENTRY_ID: source_entry,
                    "description": "WhatsApp message received",
                }
            },
            event.context,
        )

    return hass.bus.async_listen(EVENT_MESSAGE_RECEIVED, event_listener)
