"""Constants for the WhatsApp Integration integration."""

DOMAIN = "wa_bridge"
CONF_HOST = "host"
CONF_PORT = "port"
CONF_TOKEN = "token"
CONF_NAME = "name"

# Optional service / trigger field selecting which bridge (config entry) to use.
ATTR_CONFIG_ENTRY_ID = "config_entry_id"
# Added to every fired event so automations can tell bridges apart.
ATTR_INSTANCE = "instance"

DEFAULT_NAME = "WhatsApp"

DEFAULT_HOST = "ws://localhost:3000"

CONF_TARGETS = "targets"
CONF_TARGET_ID = "id"
CONF_TARGET_NAME = "name"
CONF_NUMBER = "number"
CONF_GROUP = "group"
CONF_GROUP_ID = "group_id"

# Registered on the notify domain as notify.whatsapp
NOTIFY_SERVICE_NAME = "whatsapp"

EVENT_MESSAGE_RECEIVED = "whatsapp_message_received"
EVENT_POLL_VOTE_RECEIVED = "whatsapp_poll_vote_received"
EVENT_GROUPS_RECEIVED = "whatsapp_groups_received"

SERVICE_SEND_MESSAGE = "send_message"
SERVICE_SEND_BROADCAST = "send_broadcast"
SERVICE_SEND_POLL = "send_poll"
SERVICE_SEND_EVENT = "send_event"
SERVICE_GET_GROUPS = "get_groups"
SERVICE_SET_GROUP_SUBJECT = "set_group_subject"
SERVICE_SET_GROUP_PICTURE = "set_group_picture"
