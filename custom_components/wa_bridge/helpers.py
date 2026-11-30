"""Pure helpers shared by the config flow and the integration setup."""

from __future__ import annotations


def normalize_host(host: object | None) -> str:
    """Return a bridge URL normalized for use as a config entry unique_id.

    Lowercased, stripped, and without trailing slashes, so that
    ``ws://Host:3000/`` and ``ws://host:3000`` identify the same bridge.
    """
    if host is None:
        return ""
    return str(host).strip().rstrip("/").lower()
