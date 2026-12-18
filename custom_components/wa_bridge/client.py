import asyncio
import json
import logging
from collections.abc import Callable

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession

_LOGGER = logging.getLogger(__name__)

class WhatsAppBridge:
    def __init__(
        self,
        hass: HomeAssistant,
        host: str,
        token: str,
        on_auth_failed: Callable[[], None] | None = None,
    ):
        self.hass = hass
        self.host = host.strip()
        # Trim like the bridge does, so a token pasted with surrounding
        # whitespace still matches the configured secret.
        self.token = token.strip()
        self._on_auth_failed = on_auth_failed
        self._session = None
        self._ws = None
        self._running = False
        self.connection_status = "disconnected"
        self.whatsapp_status: str | None = None
        self._group_waiters: list[asyncio.Future] = []
        self._groups_timeout = 30

    @property
    def _auth_headers(self) -> dict[str, str]:
        """Return the handshake headers proving the shared secret.

        The token is never logged or included in error messages.
        """
        return {"Authorization": f"Bearer {self.token}"}

    async def start(self, event_callback=None):
        self._running = True
        
        while self._running:
            try:
                if not self._session:
                    self._session = async_get_clientsession(self.hass)

                _LOGGER.info("Connecting to WhatsApp Bridge at %s", self.host)
                async with self._session.ws_connect(
                    self.host, headers=self._auth_headers
                ) as ws:
                    self._ws = ws
                    self.whatsapp_status = None
                    self.connection_status = "connected"
                    _LOGGER.info("Connected to WhatsApp Bridge")
                    
                    async for msg in ws:
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            data = json.loads(msg.data)
                            if data.get("type") == "status":
                                self.whatsapp_status = data.get("status")
                            elif data.get("type") == "qr":
                                self.whatsapp_status = "qr"
                            if data.get("type") == "get_groups_response":
                                # Resolve service callers first; the event
                                # callback still fires the public event.
                                self._resolve_group_waiters(data)
                            if event_callback:
                                await event_callback(data)
                        elif msg.type == aiohttp.WSMsgType.ERROR:
                            _LOGGER.error("WhatsApp Bridge connection error: %s", ws.exception())
                            break
                self.whatsapp_status = None
                self._fail_group_waiters("WhatsApp Bridge is not connected")
            except aiohttp.WSServerHandshakeError as err:
                if err.status in (401, 403):
                    # Bad shared secret: retrying will never succeed. Stop and
                    # ask Home Assistant to prompt for a fresh token (the
                    # config entry's reauth flow preserves existing options).
                    self.connection_status = "auth_failed"
                    self._running = False
                    _LOGGER.error(
                        "WhatsApp Bridge rejected the API token (HTTP %s). "
                        "Re-authenticate the integration with a valid token.",
                        err.status,
                    )
                    if self._on_auth_failed is not None:
                        try:
                            self._on_auth_failed()
                        except Exception:
                            _LOGGER.exception(
                                "Error starting reauthentication for the WhatsApp Bridge"
                            )
                    return
                _LOGGER.error("Error connecting to WhatsApp Bridge: %s", err)
                self.connection_status = "error"
            except Exception as e:
                 _LOGGER.error("Error connecting to WhatsApp Bridge: %s", e)
                 self.connection_status = "error"
            
            if self._running:
                self.connection_status = "reconnecting"
                _LOGGER.info("Reconnecting in 5 seconds...")
                await asyncio.sleep(5)

    async def _send_json(self, payload: dict) -> None:
        """Send a command, keeping ids and numbers as text.

        Templates render "441234567890" or a group id to an int. JavaScript
        can't hold an 18-digit group id exactly, so the bridge would get a
        rounded, wrong id. Sending them as strings avoids that.
        """
        for key in ("number", "group_name", "group_id"):
            if payload.get(key) is not None:
                payload[key] = str(payload[key]).strip()
        for key in ("targets", "mentions"):
            if isinstance(payload.get(key), list):
                payload[key] = [str(item).strip() for item in payload[key]]
        await self._ws.send_json(payload)

    async def stop(self):
        self._running = False
        self._fail_group_waiters("WhatsApp Bridge is not connected")
        if self._ws:
            await self._ws.close()

    async def send_message(
        self,
        number: str | None,
        message: str,
        group_name: str | None = None,
        group_id: str | None = None,
        media: dict | None = None,
        mentions: list | None = None,
        expiration: int | None = None,
    ):
        """Send a message via the bridge."""
        self._ensure_ready("message")

        payload = {
            "type": "send_message",
            "message": message
        }

        if number:
            payload["number"] = number

        if group_name:
            payload["group_name"] = group_name

        if group_id:
            payload["group_id"] = group_id

        if media:
            payload["media"] = media

        if expiration is not None:
            payload["expiration"] = expiration

        if mentions:
            payload["mentions"] = mentions

        if not number and not group_name and not group_id:
             raise HomeAssistantError("Neither number, group_name, nor group_id provided")

        await self._send_json(payload)

    async def send_broadcast(self, targets: list[str], message: str, media: dict | None = None):
        """Send a broadcast message via the bridge."""
        self._ensure_ready("broadcast")

        payload = {
            "type": "broadcast",
            "targets": targets,
            "message": message
        }
        
        if media:
            payload["media"] = media
        
        await self._send_json(payload)

    async def send_poll(self, number: str | None, group_name: str | None, message: str, options: list[str], allow_multiple_answers: bool, group_id: str | None = None):
        """Send a poll via the bridge."""
        self._ensure_ready("poll")

        payload = {
            "type": "send_poll",
            "message": message,
            "options": options,
            "allow_multiple_answers": allow_multiple_answers
        }

        if number:
            payload["number"] = number

        if group_name:
            payload["group_name"] = group_name

        if group_id:
            payload["group_id"] = group_id

        if not number and not group_name and not group_id:
             raise HomeAssistantError("Neither number, group_name, nor group_id provided for poll")

        await self._send_json(payload)

    async def send_event(self, number: str | None, group_name: str | None, group_id: str | None, name: str, description: str | None = None, location: str | None = None, start_time: str = None, end_time: str | None = None, call_type: str | None = None):
        """Send an event via the bridge."""
        self._ensure_ready("event")

        payload = {
            "type": "send_event",
            "name": name,
            "start_time": start_time,
        }

        if number:
            payload["number"] = number
        if group_name:
            payload["group_name"] = group_name
        if group_id:
            payload["group_id"] = group_id
        if description:
            payload["description"] = description
        if location:
            payload["location"] = location
        if end_time:
            payload["end_time"] = end_time
        if call_type:
            payload["call_type"] = call_type

        if not number and not group_name and not group_id:
            raise HomeAssistantError("Neither number, group_name, nor group_id provided for event")

        await self._send_json(payload)

    def _ensure_ready(self, what: str) -> None:
        """Raise unless the bridge is up and WhatsApp is linked/ready."""
        if not self._ws or self._ws.closed:
            raise HomeAssistantError(
                f"WhatsApp Bridge is not connected, so the {what} was not sent."
            )
        if self.whatsapp_status == "qr":
            raise HomeAssistantError(
                f"WhatsApp Bridge is not linked to WhatsApp yet, so the {what} "
                "was not sent. Scan the QR code from the Home Assistant "
                "notification."
            )
        if self.whatsapp_status not in ("ready", "authenticated"):
            raise HomeAssistantError(
                "WhatsApp Bridge is not connected to WhatsApp right now "
                f"(status: {self.whatsapp_status or 'unknown'}), so the {what} "
                "was not sent."
            )

    def _resolve_group_waiters(self, data: dict) -> None:
        """Resolve pending get_groups callers with the bridge's answer."""
        error = data.get("error")
        for waiter in self._group_waiters:
            if waiter.done():
                continue
            if error:
                waiter.set_exception(HomeAssistantError(f"WhatsApp Bridge error: {error}"))
            else:
                waiter.set_result(data.get("data") or [])
        self._group_waiters.clear()

    def _fail_group_waiters(self, message: str) -> None:
        """Fail pending get_groups callers when the connection is gone."""
        for waiter in self._group_waiters:
            if not waiter.done():
                waiter.set_exception(HomeAssistantError(message))
        self._group_waiters.clear()

    async def get_groups(self):
        """Return the list of groups known to the bridge."""
        if not self._ws or self._ws.closed:
            raise HomeAssistantError("WhatsApp Bridge is not connected")

        waiter = self.hass.loop.create_future()
        self._group_waiters.append(waiter)
        try:
            await self._send_json({"type": "get_groups"})
            async with asyncio.timeout(self._groups_timeout):
                return await waiter
        except TimeoutError as err:
            raise HomeAssistantError("Timed out waiting for the group list") from err
        finally:
            if waiter in self._group_waiters:
                self._group_waiters.remove(waiter)

    async def set_group_subject(self, group_id: str, subject: str):
        """Set a group's subject (name) via the bridge."""
        self._ensure_ready("group subject change")

        await self._send_json({
            "type": "set_group_subject",
            "group_id": group_id,
            "subject": subject
        })

    async def set_group_picture(self, group_id: str, media: dict):
        """Set a group's picture via the bridge."""
        self._ensure_ready("group picture change")

        await self._send_json({
            "type": "set_group_picture",
            "group_id": group_id,
            "media": media
        })
