# WhatsApp Bridge (second number)

This add-on runs a second instance of the WhatsApp Bridge so you can link a
**second WhatsApp number** to Home Assistant. It runs the same bridge code as
the main "WhatsApp Bridge" add-on — the Supervisor pulls the published image —
but with its own configuration, port, and WhatsApp session.

## Setup

1. Install this add-on next to the main WhatsApp Bridge add-on.
2. Open the **Configuration** tab and set **API token** to a long random secret
   (`openssl rand -hex 32`). It must be **different** from the main add-on's
   token — the two bridges are independent.
3. If you save received media, point **Media Download Path** at a separate
   folder, for example `/media/whatsapp-2`.
4. Start the add-on. On the host it is published on port **3001** (the main
   add-on uses 3000).
5. In Home Assistant, add a second **WhatsApp Bridge** integration entry
   (Settings → Devices & services → Add integration) with this add-on's
   hostname from the **Info** tab and container port 3000, for example
   `ws://cf9fc682-ha-wa-bridge-2:3000` (or `ws://<your HA host IP>:3001`),
   and this add-on's token.
6. Scan the QR code shown in the add-on log under
   **WhatsApp → Linked devices** on the second phone.

Both integrations expose the same `wa_bridge.*` services and `notify.whatsapp`;
pass `config_entry_id` in the service call data to pick which bridge sends a
message. Received events carry `config_entry_id` and `instance` so automations
can tell the two numbers apart, and device triggers are bound to the device of
the bridge that raised them.
