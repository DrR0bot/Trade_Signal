"""ntfy push notifications: one web request per alert, no account needed."""

from __future__ import annotations

import requests


class NtfyError(RuntimeError):
    """Sending failed. The message never includes the topic, which works like a password."""


def send(
    server: str, topic: str, text: str, click_url: str | None = None, session=None
) -> None:
    """Publish an alert. The first line becomes the title; tapping opens click_url."""
    title, _, body = text.partition("\n")
    payload = {"topic": topic, "title": title, "message": body or title}
    if click_url:
        payload["click"] = click_url
    http = session or requests
    try:
        # JSON publishing goes to the server root, not to the topic URL.
        response = http.post(server.rstrip("/") + "/", json=payload, timeout=15)
    except requests.RequestException as exc:
        raise NtfyError(f"could not reach ntfy ({type(exc).__name__})") from None
    if response.status_code >= 400:
        raise NtfyError(f"ntfy returned HTTP {response.status_code}")
