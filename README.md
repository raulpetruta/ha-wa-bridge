> **Disclaimer**
> This project is not affiliated, associated, authorized, endorsed by, or in any way officially connected with WhatsApp or any of its subsidiaries or its affiliates. The official WhatsApp website can be found at [whatsapp.com](https://www.whatsapp.com). "WhatsApp" as well as related names, marks, emblems and images are registered trademarks of their respective owners. Also it is not guaranteed you will not be blocked by using this method. WhatsApp does not allow bots or unofficial clients on their platform, so this shouldn't be considered totally safe. For any businesses looking to integrate with WhatsApp for critical applications, we highly recommend using officially supported methods, such as Twilio's solution or other alternatives. You might also consider the [official API](https://developers.facebook.com/documentation/business-messaging/whatsapp/overview).

# Home Assistant WhatsApp Integration

[![HACS](https://img.shields.io/badge/HACS-Default-41BDF5.svg)](https://hacs.xyz)
[![hassfest](https://github.com/raulpetruta/ha-wa-bridge/actions/workflows/hassfest.yaml/badge.svg)](https://github.com/raulpetruta/ha-wa-bridge/actions/workflows/hassfest.yaml)

A custom integration to send and receive WhatsApp messages in Home Assistant naturally. It uses a local [Baileys](https://github.com/WhiskeySockets/Baileys) bridge running in Docker, without Chromium.

## Features
- **Send Messages**: Use the `wa_bridge.send_message` service in HA.
- **Notify**: Use the standard `notify.whatsapp` service, or save a chat as a notify entity and call `notify.send_message`.
- **Group Messaging**: Send messages to WhatsApp groups by name or by group ID.
- **Mentions**: Tag people in a group message with a `mentions` list on `wa_bridge.send_message`. A bare phone number is enough. The bridge adds `@number` when it is not already in the text.
- **Group ID Support**: Target groups by their stable ID instead of name — automations won't break when a group is renamed.
- **Get Groups**: Retrieve all WhatsApp groups with their IDs using the `wa_bridge.get_groups` service.
- **Set Group Subject**: Dynamically update a group's name using the `wa_bridge.set_group_subject` service — perfect for automating group names based on schedules or sensor values.
- **Set Group Picture**: Update a group's picture using the `wa_bridge.set_group_picture` service.
- **Receive Messages**: Trigger automations when messages arrive (including WhatsApp Community channels).
- **Send Events**: Send WhatsApp calendar events with name, location, and time using the `wa_bridge.send_event` service.
- **Receive Filtering**: Disable incoming messages entirely or restrict to specific groups to save resources.
- **Easy Auth**: Scan a QR code in Home Assistant to link your account.
- **Secure by default**: The bridge requires an API token before it accepts commands, and received media is documented to live outside Home Assistant's public `/local/` folder.

## Security

The bridge can send WhatsApp messages as your linked account, read incoming messages, and change groups, so it must never be reachable without authentication.

- **The API token is required.** The bridge refuses to start until a shared secret is configured. Set it as the add-on option `api_token` (or the `API_TOKEN` environment variable for Docker), then enter the same value in the integration's **API token** field. Use at least 16 characters; generate a strong value with:

  ```bash
  openssl rand -hex 32
  ```

- For Docker Compose, set `API_TOKEN` in your shell or in a `.env` file next to the compose file (`.env` is gitignored). The example fails closed and will not start while `API_TOKEN` is unset.
- The integration authenticates with the WebSocket `Authorization: Bearer <token>` header. The bridge rejects unauthenticated connections with HTTP 401. The `?token=` query parameter exists as a fallback for manual testing only.
- Never log or share the token. Do not expose port `3000` to the internet: keep the bridge on your local network (or reach it through a VPN) and restrict the port with your firewall or container network if possible.
- If you change the token later, update it in Home Assistant when it prompts you to **Re-authenticate**; otherwise the saved token stops the client from reconnecting.
- **Received media must not live under `/config/www`.** Everything below `/config/www` is served **unauthenticated** at `/local/`. Point `media_download_path` at a location Home Assistant does not serve, such as `/media/whatsapp`. If an older version saved media under `/config/www`, move or delete those files: they stay readable at their old `/local/` URLs until you do.

## Usage

### Disappearing messages (optional)

Update **both** components first. Older bridges silently ignore `expiration` and may send a persistent message.

```yaml
action: wa_bridge.send_message
data:
  number: "316XXXXXXXX"
  message: "Test verdwijnend bericht"
  expiration: 86400
```

Use `86400` (24 hours), `604800` (7 days) or `7776000` (90 days).
Omit the field for the original behavior. The action also accepts the exact
string values returned by the selector. The WebSocket field is an integer.
For a captioned image add one of these fields under `data` and use `message` as the caption.

```yaml
media_path: /config/www/chart.png  # must be allowed by Home Assistant
# Or use a URL accessible to Home Assistant instead
# media_url: https://example.org/chart.png
```

This applies to `wa_bridge.send_message`. Baileys 7.0.0-rc14 maps the
`ephemeralExpiration` send option to `contextInfo.expiration` itself.
The bridge does not change chat timers, schedule deletion or remove old messages.
Offline tests check encoded metadata. They cannot guarantee WhatsApp will honor it.
Before relying on this, send non-sensitive text and both image variants to a test
chat with a matching timer. Check the recipient for warnings and confirm the
messages disappear after the interval. Copies and saved media may remain.

#### Testing a branch on Home Assistant OS and rolling back

1. Download the branch ZIP from GitHub and extract it. Back up Home Assistant,
   including the installed bridge app and its data. Save the original integration
   folder outside `custom_components`. Record the host, port, app options and
   startup settings. Protect the backup and API token. Pause sending automations.
2. If the bridge is already a **local** app, stop it, save its original source,
   replace its source in the same local app folder with the contents of `wa-bridge/`
   and rebuild it under the same slug. Keep `run.sh` in Unix LF format. Do not
   uninstall or log out. Reusing the same app preserves its `/data/baileys_auth`
   directory under normal conditions. Check for ready status after starting.
3. For a **repository-installed** app, a branch ZIP cannot update that app in place.
   For a trial, disable watchdog and automatic startup on the original, stop it
   and leave it installed. Copy the ZIP's `wa-bridge/` directory into the local
   apps folder. With Terminal & SSH 10.6.0 over SFTP, the resulting path is
   `/local_apps/wa-bridge/config.yaml`. Refresh the app store, install the local WhatsApp Bridge,
   set the same options, private API token and port, then start it. The local app
   has separate storage and usually needs a new linked device via QR. Leave the
   original device linked. If relinking is unacceptable, wait for an in-place
   release from the same repository. Never run both on the same port.
4. Replace `/config/custom_components/wa_bridge/` with the ZIP’s
   `custom_components/wa_bridge/` and restart Home Assistant Core. Keep the existing
   integration entry. If it used the old internal hostname, reconfigure it with
   the local app hostname and port 3000. Verify connection and send a test before
   resuming automations. Avoid automatic updates overwriting the trial build.
5. To roll back, pause sends, remove `expiration` from actions and stop the trial.
   Restore the old local source and rebuild, or restart the untouched original app
   after disabling startup and watchdog on the trial. Restore the original integration
   folder, restart Core, restore the previous host and startup settings, then verify
   readiness before resuming sends. If necessary restore the app data from backup.
   WhatsApp may require relinking if a session has expired or been revoked.

### Sending a Message
You can send messages to any number using the service:

```yaml
service: wa_bridge.send_message
data:
  number: "40741234567" # Country code + Number (no "+" symbol) 
  message: "Hello from Home Assistant! 🏠"
```

### Sending to a Group
You can send messages to a group by its exact name:

```yaml
service: wa_bridge.send_message
data:
  group: "Family Group" # Exact name of the group
  message: "Dinner is ready! 🍽️"
```

### Sending to a Group by ID
You can send messages to a group using its stable ID. This is recommended for automations since the ID doesn't change when the group is renamed. Use the `wa_bridge.get_groups` service to find group IDs; or check the add on logs while sending / receiving a message for a group to get the ID. If you put a group *name* in `group_id` by mistake, the bridge looks it up as a name instead of failing silently.

```yaml
service: wa_bridge.send_message
data:
  group_id: "120363012345678901" # Group ID (use get_groups to find this)
  message: "Dinner is ready! 🍽️"
```

### Mentioning people
`mentions` tags phone numbers in a group message. Use the country code and no `+`. A bare number, `number@c.us`, or `number@s.whatsapp.net` all work. If the message does not already contain `@number`, the bridge adds it so WhatsApp can highlight the person.

```yaml
service: wa_bridge.send_message
data:
  group_id: "120363012345678901"
  message: "hello world"
  mentions:
    - "40741234567"
```

Mentions are sent with text, photo, and video messages.

### Notify

`notify.whatsapp` sends a text message with Home Assistant's standard notify fields. `target` is a phone number (country code, no `+`) or a group name. A list sends the same message to each chat. An optional `title` is sent as the first line.

```yaml
action: notify.whatsapp
data:
  message: "Hello from Home Assistant! 🏠"
  target: "40741234567"
```

Use `data` for a group ID, or to attach a file:

```yaml
action: notify.whatsapp
data:
  message: "Dinner is ready! 🍽️"
  data:
    group_id: "120363012345678901" # OR number / group, plus optional media_url or media_path
```

Saved chats also show up as notify entities, so you can pick them in the automation editor.

1. Open **Settings → Devices & services → WhatsApp Bridge → Configure**.
2. Add a notification target.
3. Name the chat and set one destination: a phone number, a group name, or a group ID.

A target named `Family` shows up as `notify.whatsapp_family`.

```yaml
action: notify.send_message
target:
  entity_id: notify.whatsapp_family
data:
  message: "Dinner is ready! 🍽️"
  title: "Home" # Optional. Sent as the first line.
```

`wa_bridge.send_message` is unchanged.

### Retrieving Group IDs
Use the `wa_bridge.get_groups` service to retrieve all your WhatsApp groups with their IDs. Run it in **Developer tools > Actions** to see the list directly in the response panel, or capture it in a script with a response variable:

```yaml
service: wa_bridge.get_groups
response_variable: groups
```

The results are also fired as a `whatsapp_groups_received` event, so you can listen for them with an automation instead:

```yaml
trigger:
  - platform: event
    event_type: whatsapp_groups_received
action:
  - service: persistent_notification.create
    data:
      title: "WhatsApp Groups"
      message: >
        {% for group in trigger.event.data.groups %}
        - {{ group.name }}: {{ group.id }}
        {% endfor %}
```

### Setting a Group Subject (Name)
You can dynamically update a group's name using the `wa_bridge.set_group_subject` service. This is useful for automating group names based on schedules or template sensors. Requires admin permissions in the group.

```yaml
service: wa_bridge.set_group_subject
data:
  group_id: "120363012345678901" # Group ID (use get_groups to find this)
  subject: "Weekly Meeting - Monday 7PM"
```

### Setting a Group Picture
You can update a group's picture using the `wa_bridge.set_group_picture` service. Supports both URL and local path. Requires admin permissions in the group.

#### Using a URL
```yaml
service: wa_bridge.set_group_picture
data:
  group_id: "120363012345678901" # Group ID (use get_groups to find this)
  media_url: "https://example.com/group-photo.jpg"
```

#### Using a Local File
```yaml
service: wa_bridge.set_group_picture
data:
  group_id: "120363012345678901" # Group ID (use get_groups to find this)
  media_path: "/config/group-photo.jpg"
```

## Sending Broadcast Messages
You can send messages to multiple targets using the service:

```yaml
service: wa_bridge.send_broadcast
data:
  message: "Hello everyone! This is a broadcast."
  targets:
    - "Family Group"      # Group name
    - "40741234567"       # Phone number
```

### Sending Polls
You can send polls using the `wa_bridge.send_poll` service:

```yaml
service: wa_bridge.send_poll
data:
  message: "What should we have for dinner?"
  options:
    - "Pizza"
    - "Sushi"
    - "Burgers"
  allow_multiple_answers: true
  number: "40741234567" # OR group: "Group Name" OR group_id: "120363012345678901"
```

### Sending Events
You can send WhatsApp calendar events using the `wa_bridge.send_event` service. Events include a name, start time, and optional description, location, end time, and call link.

```yaml
service: wa_bridge.send_event
data:
  number: "40741234567" # OR group: "Group Name" OR group_id: "120363012345678901"
  name: "Weekly Team Meeting"
  description: "Discuss project updates and next steps"
  location: "Conference Room A" # OR meeting link https://teams.microsoft.com/l/meetup-join/
  start_time: "2026-06-15T14:00:00"
  end_time: "2026-06-15T15:00:00"
  call_type: "video" # Optional: video, voice, or none
```

#### Minimal Example
Only `name` and `start_time` are required:

```yaml
service: wa_bridge.send_event
data:
  number: "40741234567"
  name: "Dentist Appointment"
  start_time: "2026-06-20T10:30:00"
```

### Automation Trigger for Polls
Trigger actions when a user votes on a poll using the `whatsapp_poll_vote_received` event.

The event contains:
- `voter`: The phone number of the voter (e.g. `40741234567`)
- `selectedOptions`: An array of the options selected
- `group_id`: The ID of the group if the poll was in a group, otherwise null

```yaml
trigger:
  - platform: event
    event_type: whatsapp_poll_vote_received
    # Optional: trigger only for a specific voter
    # event_data:
    #   voter: "40741234567" 
action:
  - service: notify.persistent_notification
    data:
      message: "Received a vote from {{ trigger.event.data.voter }}! Selected options: {{ trigger.event.data.selectedOptions | map(attribute='name') | list | join(', ') }}"
```

### Sending Media
You can send images or files using either a URL (`media_url`) or a local path (`media_path`). What arrives on the phone depends on the file type:

- **JPG/PNG/WebP** arrive as photos, **MP4 (H.264)** as video, audio as audio.
- **`gif_playback: true`** (on `send_message` and `notify.whatsapp` `data`) loops an MP4 like a GIF — no sound, autoplays.
- **GIF files arrive as a file attachment** — WhatsApp does not accept GIF images sent as photos.
- Anything else arrives as a document.

#### Using a URL
```yaml
service: wa_bridge.send_message
data:
  number: "40741234567"
  message: "Check this out!"
  media_url: "https://www.home-assistant.io/images/favicon.ico"
```

#### Using a Local File
Ensure the path is accessible by Home Assistant, for example under `/config` or `/media`. Other folders must be listed in `allowlist_external_dirs` in `configuration.yaml`:

```yaml
homeassistant:
  allowlist_external_dirs:
    - /media/security
```

Avoid `/config/www` for private files, because everything there is served unauthenticated at `/local/`.
```yaml
service: wa_bridge.send_broadcast
data:
  targets: ["Family Group", "40741234567"]
  message: "Security Snapshot"
  media_path: "/config/camera_snapshot.jpg"
```

### Automation Trigger
Trigger actions when a specific message is received:

```yaml
trigger:
  - platform: wa_bridge
    from_number: "40741234567"
    contains_text: "Turn on lights" # Optional
action:
  - service: light.turn_on
    target:
      entity_id: light.living_room
```

Messages you send yourself (from your phone or WhatsApp Web) are ignored by default. If you're testing a trigger by messaging from the same account the bridge is linked to, turn on `detect_own_messages` in the add-on options (group messages only).

#### Message details
Every received message is available to automations as `trigger.event.data.*`:

- `from` – sender JID for direct messages, the group JID for group messages
- `to` – your own JID (DM) or the group JID
- `body` – message text (or media caption)
- `sender` – the sender's phone number (works for DMs and group participants; empty until WhatsApp maps their number)
- `senderName` – the sender's WhatsApp display name, when known
- `author` – participant JID for group messages (`null` for DMs)
- `isGroup`, `chatName`, `groupId`, `fromMe`, `timestamp`, `hasMedia`
- `mediaPath`, `mediaFilename`, `mediaMimetype` – only when media was downloaded

The trigger also exposes `trigger.sender` and `trigger.sender_name` shortcuts:

```yaml
trigger:
  - platform: wa_bridge
action:
  - service: notify.persistent_notification
    data:
      message: "{{ trigger.sender_name }} ({{ trigger.sender }}): {{ trigger.event.data.body }}"
```

### Group Message Trigger
To trigger an automation from a group message, use `from_group` with the exact group name:

```yaml
trigger:
  - platform: wa_bridge
    from_group: "Family Group"
    contains_text: "Dinner" # Optional
action:
  - service: notify.persistent_notification
    data:
      message: "Dinner time!"
```

### Group Message Trigger by ID
For more stable automations, use `from_group_id` instead of `from_group`. The group ID remains the same even if the group name changes:

```yaml
trigger:
  - platform: wa_bridge
    from_group_id: "120363012345678901"
    contains_text: "Dinner" # Optional
    equals_text: "Dinner ready" # Optional
action:
  - service: notify.persistent_notification
    data:
      message: "Dinner time!"
```

### Channel Message Trigger
WhatsApp Community channels are treated as groups internally. You can trigger automations from channel messages using `from_group` or `from_group_id`, just like regular groups:

```yaml
trigger:
  - platform: wa_bridge
    from_group: "Announcements" # Exact channel name
    contains_text: "update" # Optional
    equals_text: "update received" # Optional
action:
  - service: notify.persistent_notification
    data:
      message: "New channel update received!"
```

For more stable automations, use `from_group_id` with the channel's numeric ID. Channel events use a `@newsletter` id. A bare number still matches, with or without `@g.us` or `@newsletter`. The ID remains the same even if the channel is renamed:

```yaml
trigger:
  - platform: wa_bridge
    from_group_id: "120363428200052636" # Channel ID from the bridge logs
    contains_text: "update" # Optional
action:
  - service: notify.persistent_notification
    data:
      message: "New channel update received!"
```

## Installation

You need two pieces: the integration (installed from the Home Assistant Marketplace) and the bridge it talks to.

### 1. Install the Integration

#### Option A: Home Assistant Marketplace (Recommended)
1.  Open **Settings > Marketplace**, search for **WhatsApp Bridge** and install it (Home Assistant 2026.11 or newer).
2.  If Home Assistant asks for a restart, restart it. Then set it up as described in [Integration Setup](#integration-setup).

On older Home Assistant versions, install [HACS](https://hacs.xyz/), search for **WhatsApp Bridge** under HACS > Integrations, click **Download** and restart.

> The Marketplace installs only the integration. It does nothing until the bridge from step 2 is running.

#### Option B: Manual Installation
1.  Copy the `custom_components/wa_bridge` folder to your Home Assistant `config/custom_components/` directory.
2.  Restart Home Assistant.

### 2. Run the Bridge

#### Option A: Home Assistant Add-on (Recommended for HA OS)
1.  Go to **Settings > Add-ons > Add-on Store**.
2.  Click the **dots (top-right) > Repositories**.
3.  Add this repository URL: `https://github.com/raulpetruta/ha-wa-bridge`
4.  Reload the store and install **WhatsApp Bridge**.
5.  Open the **Configuration** tab, generate an API token with `openssl rand -hex 32`, paste it into **API token** and save. The add-on will not start without it, and the same token is needed when you add the integration.
6.  Start the Add-on. Accounts linked before v2.4.0 need to scan the QR code again. The bridge no longer keeps a browser session. Logging out of the linked device clears the saved session and waits for you to restart the add-on before it shows a new QR code.

#### Option B: Docker (For Container/Core users)
This project requires a small bridge service. Create a `docker-compose.yaml` file with the following content:

```yaml
services:
  ha-wa-bridge:
    image: ghcr.io/raulpetruta/ha-wa-bridge:latest
    container_name: ha-wa-bridge
    restart: unless-stopped
    ports:
      # Keep this port off the internet: every connection must present API_TOKEN.
      - "3000:3000"
    volumes:
      - ${CONFIG_DIR}/ha-wa-bridge/.wa_auth:/usr/src/app/.wwebjs_auth
      # Received media is stored outside /config/www, which HA serves unauthenticated
      - ${MEDIA_DIR}/whatsapp:/media/whatsapp
    environment:
      # REQUIRED: shared secret the integration must send. Generate: openssl rand -hex 32
      # Compose refuses to start while API_TOKEN is unset (set it in your shell or .env).
      - "API_TOKEN=${API_TOKEN:?set API_TOKEN to a long random secret (run openssl rand -hex 32)}"

      # Forward messages you send yourself (groups only)
      - DETECT_OWN_MESSAGES=false

      # Incoming message mode: all | disabled | groups_only | numbers_only
      # - all          → forward everything (default)
      # - disabled     → send-only mode, no incoming messages processed
      # - groups_only  → group chats only, ignore 1-to-1 messages
      # - numbers_only → direct messages from ALLOWED_NUMBERS only
      - INCOMING_MESSAGES_MODE=all

      # Logging level for incoming messages: FULL | COMPACT | NONE
      # - FULL    → log entire message payload (default)
      # - COMPACT → log only sender and message type
      # - NONE    → disable logging for incoming messages
      - INCOMING_MESSAGE_LOG_LEVEL=FULL

      # Save received photos and files outside /config/www
      - MEDIA_DOWNLOAD_PATH=/media/whatsapp

      # Comma-separated group names — only these groups are forwarded (optional)
      # - ALLOWED_GROUPS=Family Group,Work Team

      # Comma-separated phone numbers without '+' — only these numbers are forwarded (optional)
      # Required for numbers_only mode
      # - ALLOWED_NUMBERS=40741234567,49123456789
```

Before starting the container, set `API_TOKEN` to a real secret (`export API_TOKEN=$(openssl rand -hex 32)`) or put it in a `.env` file next to the compose file (`.env` is gitignored). Compose refuses to start while it is unset. `${CONFIG_DIR}` is your Home Assistant config folder and `${MEDIA_DIR}` is a folder for received media.

Then run:
```bash
docker-compose up -d
```

### Upgrading from 2.x

Version 3.0.0 renames the integration domain from `whatsapp` to `wa_bridge`, because `whatsapp` is already used by another integration in the HACS catalog. This is a breaking change:

1. Remove the old **WhatsApp Integration** entry under **Settings → Devices & services**. The Marketplace won't uninstall it while it's still set up.
2. Get rid of the old code. Which way depends on what you see:
   - **The Marketplace update fails** with "changed its domain from whatsapp to wa_bridge, uninstall it and install it again": do exactly that. In **Settings → Marketplace**, uninstall it, restart Home Assistant, then install **WhatsApp Bridge** again. Uninstalling removes the old `custom_components/whatsapp` folder, and the reinstall puts 3.x in `custom_components/wa_bridge`.
   - **Both "WhatsApp Integration" and "WhatsApp Bridge" are listed** (the update already went through, for example in HACS before 2026.11): delete the `custom_components/whatsapp` folder by hand (File editor, Samba or SSH app), then restart. The Marketplace only tracks the new `wa_bridge` folder, so uninstalling there won't remove the old one.
3. Add **WhatsApp Bridge** under **Settings → Devices & services → Add Integration**, with the same bridge WebSocket URL and the API token configured in the bridge. The bridge add-on or container stays linked to your WhatsApp account.
4. Update your automations and scripts:
   - Services: `whatsapp.send_message` (and the other `whatsapp.*` services) become `wa_bridge.*`.
   - Triggers: `platform: whatsapp` becomes `platform: wa_bridge`, and device triggers need to be picked again.
   - Unchanged: `notify.whatsapp`, the `whatsapp_*_received` events, and the bridge configuration.

The API token introduced in 3.1.0 is required as well — see **Upgrading from 3.0.x** below for the bridge-side steps.

### Upgrading from 3.0.x

Version 3.1.0 made the bridge API token mandatory and changed the recommended location for received media. Version 3.1.1 tightened the defaults: the add-on requires a token of at least 16 characters, only mounts `/media`, and Home Assistant prompts for reauthentication if the bridge later rejects the token.

1. Generate a token with at least 16 characters: `openssl rand -hex 32`.
2. Add the token to the bridge: Add-on users open the **Configuration** tab and set **API token**, then save and restart the add-on. Docker users set `API_TOKEN=<token>` in the container environment and restart it.
3. Update the integration: **WhatsApp Bridge must be updated first** (in the Marketplace, or HACS on older Home Assistant) — the add-on and the integration update independently, and integrations older than 3.1.0 cannot send a token at all. Then Home Assistant shows a **Reauthenticate** prompt for the existing entry. Enter the same token (the bridge URL is pre-filled) and submit. Reauthentication keeps your saved notify targets. If no prompt appears, reload the integration or restart Home Assistant. Removing and re-adding the integration also works, but it deletes the saved notify targets, so recreate them afterwards.
4. If `media_download_path` points under `/config/www`, move the files to `/media/whatsapp` (mount that folder for Docker), remove the old folder, then update the option and restart the bridge. Do not leave private files under `/config/www`: they remain readable at `/local/` until they are moved or deleted. As of 3.1.1 the add-on only mounts `/media`, so it can no longer write to `/config`.
5. If the bridge logs that it is refusing to start without an API token, the option is still empty — set it before starting the container.

From 3.1.2, the add-on also raises a **Home Assistant notification** when it rejects a connection, so a token problem is visible in the UI instead of only in the add-on log.

### Troubleshooting

#### API token set, but messages still don't send

The token must exist in **both** places: the add-on's **Configuration** tab *and* the integration entry. If the add-on log shows `Rejected WebSocket client` warnings, work through this list:

- **You still have the old 2.x integration.** If **Settings → Devices & services** lists **WhatsApp Integration** (version 2.x), that's the old integration under a different name, and it can't send a token or show a Reauthenticate card. Remove it and add **WhatsApp Bridge** instead, as described in [Upgrading from 2.x](#upgrading-from-2x).
- **The integration is out of date.** Integrations older than 3.1.0 cannot send a token, so the bridge rejects them no matter what the add-on option says. Update **WhatsApp Bridge** in the Marketplace (or HACS) — it updates separately from the add-on — then restart Home Assistant and enter the token when prompted.
- **WhatsApp Bridge was downloaded but never added.** Installing it from the Marketplace/HACS only downloads it. Go to **Settings → Devices & services → Add Integration → WhatsApp Bridge** and enter the bridge URL and token (see [Integration Setup](#integration-setup)).
- **The token doesn't match.** Open **Settings → Devices & services → WhatsApp Bridge** and use **Reauthenticate** with exactly the same value as the add-on's `api_token` option. The prompt may appear as a repair card on the integration page, not necessarily under the notification bell. If there is no card, use **⋮ → Reload** on the integration or restart Home Assistant to trigger it.
- **Last resort:** remove and re-add the integration. This works, but it deletes the saved notify targets — recreate them afterwards.
- Check the add-on log for the rejection messages — they say whether a token was missing or wrong. If the bridge itself shows a QR code, re-link WhatsApp under **WhatsApp → Linked devices** on your phone. The phone's WhatsApp app needs no other changes.

#### Action fails with "not linked" or "not connected"

From 3.5.1, sending fails with an error instead of silently dropping the message when the bridge can't reach WhatsApp:

- **"not linked to WhatsApp yet"**: scan the QR code from the Home Assistant notification (WhatsApp → Linked devices on your phone).
- **"not connected"**: the integration can't reach the bridge. Check that the add-on is running and the bridge URL is right.
- **"not connected to WhatsApp right now"**: WhatsApp dropped the connection and the bridge is reconnecting. Try again in a minute.

If an automation should carry on even when the message can't be sent, add `continue_on_error: true` to that step:

```yaml
- action: wa_bridge.send_message
  continue_on_error: true
  data:
    group_id: "120363000000000000"
    message: "Front door opened"
```

#### Bridge stops responding until restarted

The bridge reconnects to WhatsApp on its own with exponential backoff (3s up to 60s), so a dropped connection should recover by itself — watch the add-on log for `Reconnecting to WhatsApp` lines. For extra safety, enable the **Watchdog** toggle on the add-on's **Info** tab so the Supervisor restarts it if the port stops answering. A `504 Gateway Time-out` HTML page in the add-on log viewer comes from Home Assistant's log page timing out, not from the bridge itself.

## Configuration

### Add-on Configuration
If you are using the Home Assistant Add-on, you can configure the following options in the add-on configuration tab:

- **`api_token`**: **Required.** Shared secret that every WebSocket client must send before it can control the bridge. It must be at least 16 characters; the add-on form has no default, so the add-on cannot start until it is filled in. Generate a long random value with `openssl rand -hex 32`, paste it here, and enter the same value in the integration's **API token** field. Keep the token private.

- **`detect_own_messages`**: Set to `true` to forward messages sent by your own account (e.g., from WhatsApp Web or your phone). Works for group messages only. Default: `false`.

- **`incoming_messages_mode`**: Controls which incoming messages are forwarded to Home Assistant. Accepted values:
  - `all` *(default)* – all messages are forwarded, same as previous behaviour.
  - `disabled` – the message listener is **never registered**; the container uses minimal resources and is still fully capable of sending messages.
  - `groups_only` – only messages from group chats are forwarded; 1-to-1 conversations are ignored.
  - `numbers_only` – only direct messages from phone numbers listed in `allowed_numbers` are forwarded; group messages are ignored.

- **`incoming_message_log_level`**: Controls the amount of detail logged in the Add-on logs when receiving messages or poll votes. Accepted values:
  - `FULL` *(default)* – logs the entire raw message payload.
  - `COMPACT` – logs only basic info like sender identification and message type ("Message received from X"). Message bodies and selected options are omitted.
  - `NONE` – disables all logging for incoming messages. This is the most private option.

- **`allowed_groups`**: An optional list of group names. When set, **only** messages from groups whose name matches one of the entries (case-insensitive) are forwarded. Useful if you only care about a single group. Example:
  ```yaml
  allowed_groups:
    - "Family Group"
    - "Work Team"
  ```
  Leave empty (default) to apply no group-name filter. Ignored in `numbers_only` mode.

- **`allowed_numbers`**: An optional list of phone numbers (international format, no `+`). Required when using `numbers_only` mode, where only direct messages from those numbers are forwarded. In `all` mode it also filters messages by sender. It is ignored in `groups_only` mode. Example:
  ```yaml
  allowed_numbers:
    - "40741234567"
    - "49123456789"
  ```
  Leave empty (default) to apply no number filter.

- **`media_download_path`**: Optional directory for received photos, videos, and files. Leave empty to skip downloads. The add-on has read-write access to `/media`; use `/media/whatsapp`, which Home Assistant does not serve over HTTP. Example:
  ```yaml
  media_download_path: /media/whatsapp
  ```
  Do **not** point this at `/config/www` (or anything below it): everything under `/config/www` is served **unauthenticated** at `/local/`, so received private photos and files would be readable by anyone who can reach your instance. If an older version saved media there, move or delete those files first. Files that pass the incoming-message filters are saved to the configured folder. The message event includes `mediaPath`, `mediaFilename`, and `mediaMimetype`. Use `allowed_groups` if you only want one group's photos.

  ```yaml
  trigger:
    - platform: wa_bridge
      from_group: "Photo Updates"
  action:
    - service: notify.persistent_notification
      data:
        message: "Saved {{ trigger.event.mediaPath }}"
  ```

### Docker Compose Configuration
All options are also available as environment variables. Set `API_TOKEN` in your shell or in a gitignored `.env` file next to the compose file; the example fails closed if it is unset.
```yaml
    environment:
      # REQUIRED: shared secret the integration must send (openssl rand -hex 32)
      # Compose refuses to start while API_TOKEN is unset.
      - "API_TOKEN=${API_TOKEN:?set API_TOKEN to a long random secret}"
      - DETECT_OWN_MESSAGES=false
      # Options: all | disabled | groups_only | numbers_only
      - INCOMING_MESSAGES_MODE=disabled
      # Options: FULL | COMPACT | NONE
      - INCOMING_MESSAGE_LOG_LEVEL=FULL
      # Comma-separated group names (optional)
      - ALLOWED_GROUPS=Family Group,Work Team
      # Comma-separated phone numbers without '+' (optional)
      - ALLOWED_NUMBERS=40741234567,49123456789
      # Directory for received media. Mount this path into the container and
      # keep it outside /config/www, which Home Assistant serves unauthenticated.
      - MEDIA_DOWNLOAD_PATH=/media/whatsapp
```

### Integration Setup

1.  Go to **Settings > Devices & Services**.
2.  Click **Add Integration** and search for **WhatsApp**.
3.  Enter the bridge **WebSocket URL** and the **API token** configured on the bridge, then submit. For the add-on, the hostname is shown on its **Info** tab and the port on its **Configuration** tab, for example `ws://cf9fc682-ha-wa-bridge:3000`. For Docker, use the bridge's host and port, for example `ws://homeassistant.local:3000`.
4.  The integration is added immediately. Check your **Home Assistant Notifications** (bell icon) for the QR code.
5.  **Scan the QR Code** with your WhatsApp mobile app (Linked Devices).

### Running a second WhatsApp number

Each bridge links exactly one WhatsApp account. To use a second number, run a second bridge and add the integration a second time.

#### Option A: Home Assistant OS / Supervised (second add-on)

The add-on can only be installed once per slug, so the repository ships a second add-on that runs the same published image: **WhatsApp Bridge (second number)**. Note: its first install only works once CI has published the `3.2.0` image tag — check that `ghcr.io/raulpetruta/ha-wa-bridge:3.2.0` exists before installing.

**1. Install "WhatsApp Bridge (second number)"** from the same add-on repository. Open its **Configuration** tab, set its own **API token** (a different secret than the first add-on), and if you save received media point **Media Download Path** at a separate folder such as `/media/whatsapp-2`. On the host it is published on port **3001** (the first add-on keeps 3000). Start it and link the second phone via **WhatsApp → Linked devices** as usual.

#### Option B: Docker (Container/Core, or any other host)

**1. Start a second bridge container.** It needs its own host port, its own auth and media folders (never share the session folder between bridges), and its own API token:

```yaml
services:
  ha-wa-bridge:
    image: ghcr.io/raulpetruta/ha-wa-bridge:latest
    container_name: ha-wa-bridge
    restart: unless-stopped
    ports:
      - "3000:3000"
    volumes:
      - ${CONFIG_DIR}/ha-wa-bridge/.wa_auth:/usr/src/app/.wwebjs_auth
      - ${MEDIA_DIR}/whatsapp:/media/whatsapp
    environment:
      - "API_TOKEN=${API_TOKEN:?set API_TOKEN to a long random secret}"
      - MEDIA_DOWNLOAD_PATH=/media/whatsapp

  ha-wa-bridge-2:
    image: ghcr.io/raulpetruta/ha-wa-bridge:latest
    container_name: ha-wa-bridge-2
    restart: unless-stopped
    ports:
      # Host port 3001 -> the bridge's fixed container port 3000
      - "3001:3000"
    volumes:
      # Separate session and media folders for the second account
      - ${CONFIG_DIR}/ha-wa-bridge-2/.wa_auth:/usr/src/app/.wwebjs_auth
      - ${MEDIA_DIR}/whatsapp-2:/media/whatsapp
    environment:
      # Use a different secret than the first bridge (openssl rand -hex 32)
      - "API_TOKEN=${API_TOKEN_2:?set API_TOKEN_2 to a long random secret}"
      - MEDIA_DOWNLOAD_PATH=/media/whatsapp
```

All other options (`INCOMING_MESSAGES_MODE`, `ALLOWED_GROUPS`, ...) are set per container, so each number can have its own filters. The port stays `3000` inside the container; only the host port changes.

**2. Add a second integration entry.** Go to **Settings > Devices & Services > Add Integration > WhatsApp Bridge** again. Give it a name (for example `WhatsApp Work`; it defaults to `WhatsApp 2`), enter the second bridge's URL and the second token. For the second add-on, use its hostname from the **Info** tab with the container port **3000**, for example `ws://cf9fc682-ha-wa-bridge-2:3000` (port 3001 only applies when you connect through the host's IP, for example `ws://homeassistant.local:3001`). For Docker it is the container's host and published port, for example `ws://homeassistant.local:3001`. Scan the QR code from the notification titled with that name, using the phone of the second number. Each bridge URL can only be added once.

**3. Choose the bridge in actions.** Every `wa_bridge.*` action accepts an optional `config_entry_id`. In the action editor, pick the bridge from the **Bridge** dropdown; in YAML, use the entry id (pick the bridge in **Developer tools > Actions** and switch to YAML mode to see it). Without `config_entry_id`, the first configured bridge is used, so existing automations keep working.

```yaml
action: wa_bridge.send_message
data:
  config_entry_id: 01JABCDEF0123456789XYZ   # the second bridge
  number: "40741234567"
  message: "Sent from my second number"
```

For `notify.whatsapp`, put it under `data`:

```yaml
action: notify.whatsapp
data:
  message: "Sent from my second number"
  target: "40741234567"
  data:
    config_entry_id: 01JABCDEF0123456789XYZ
```

Notify entities created from saved targets belong to their bridge, so `notify.send_message` with such an entity always uses the right number.

**4. Tell incoming messages apart.** The `whatsapp_message_received`, `whatsapp_poll_vote_received` and `whatsapp_groups_received` events include `config_entry_id` and `instance` (the entry name). The `wa_bridge` trigger accepts an optional `config_entry_id` to only fire for one bridge, and device triggers only fire for messages received by their own bridge (device):

```yaml
trigger:
  - platform: wa_bridge
    config_entry_id: 01JABCDEF0123456789XYZ
    contains_text: "status"
action:
  - action: notify.persistent_notification
    data:
      message: "{{ trigger.event.instance }}: {{ trigger.event.body }}"
```

## Credits 
Powered by [Baileys](https://github.com/WhiskeySockets/Baileys).

## Support the project
- [Buy Me a Coffee](https://buymeacoffee.com/raulpetruta)
- [PayPal](https://www.paypal.me/raulpetruta98)

## Supporters 🙏

Thanks to these legends for buying me a [coffee](https://buymeacoffee.com/raulpetruta):

- Jblox6
- @louis_remi
- Pattio
- Ni3k

Thanks to these legends for their [PayPal](https://www.paypal.me/raulpetruta98) support:

- Enrique Alarcon

## Star History

<a href="https://www.star-history.com/?repos=raulpetruta%2Fha-wa-bridge&type=date&legend=top-left">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/chart?repos=raulpetruta/ha-wa-bridge&type=date&theme=dark&legend=top-left" />
   <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/chart?repos=raulpetruta/ha-wa-bridge&type=date&legend=top-left" />
   <img alt="Star History Chart" src="https://api.star-history.com/chart?repos=raulpetruta/ha-wa-bridge&type=date&legend=top-left" />
 </picture>
</a>

## License
[MIT](LICENSE)
