"""Discord webhook and paste upload."""

from __future__ import annotations

import re
from dataclasses import dataclass

import httpx

DPASTE_URL = "https://dpaste.com/api/v2/"
HTTP_TIMEOUT = 30.0
USER_AGENT = "ElfArsenalKlogger/0.1 (https://git.etawen.dev/soniciso/elf-arsenal)"
# Discord webhook file uploads allow up to 25 MB; attach directly below this limit.
DIRECT_ATTACH_LIMIT = 8 * 1024 * 1024


@dataclass(frozen=True)
class SendResult:
    paste_url: str | None
    webhook_status: int
    attached_file: bool = False


class DiscordSendError(Exception):
    """Raised when paste upload or webhook delivery fails."""


def sanitize_paste_filename(session_name: str) -> str:
    cleaned = re.sub(r"[^\w.\- ]+", "-", session_name.strip())
    cleaned = re.sub(r"\s+", "-", cleaned).strip("-")
    return cleaned or "elf-arsenal-klog"


def upload_to_dpaste(content: str, session_name: str, client: httpx.Client) -> str:
    """Upload log content to dpaste.com and return the paste URL."""
    try:
        response = client.post(
            DPASTE_URL,
            data={
                "content": content,
                "title": session_name,
                "syntax": "text",
                "expiry_days": 30,
            },
            headers={"User-Agent": USER_AGENT},
        )
        if response.status_code not in (200, 201):
            raise DiscordSendError(
                f"Paste upload failed ({response.status_code}): {response.text[:200]}"
            )
        paste_url = response.text.strip()
        if not paste_url.startswith("http"):
            paste_url = response.headers.get("Location", paste_url)
        if not paste_url.startswith("http"):
            raise DiscordSendError(f"Unexpected dpaste response: {paste_url[:120]}")
        return paste_url
    except httpx.HTTPError as exc:
        raise DiscordSendError(f"Paste upload failed: {exc}") from exc


def post_discord_webhook(
    *,
    webhook_url: str,
    log_content: str,
    filename: str,
    paste_url: str | None,
    client: httpx.Client,
    attach_file: bool,
) -> int:
    try:
        if attach_file:
            response = client.post(
                webhook_url,
                files={
                    "file": (
                        filename,
                        log_content.encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                },
            )
        else:
            response = client.post(webhook_url, json={"content": paste_url})
        if response.status_code >= 400:
            raise DiscordSendError(
                f"Discord webhook failed ({response.status_code}): {response.text[:200]}"
            )
        return response.status_code
    except httpx.HTTPError as exc:
        raise DiscordSendError(f"Discord webhook failed: {exc}") from exc


def send_to_discord(
    *,
    webhook_url: str,
    session_name: str,
    log_content: str,
    client: httpx.Client | None = None,
) -> SendResult:
    """Upload log to dpaste (large logs) or attach directly, then notify Discord."""
    if not webhook_url.strip():
        raise DiscordSendError("Discord webhook URL is not configured.")
    if not log_content.strip():
        raise DiscordSendError("Log is empty — capture some lines before sending.")

    owns_client = client is None
    http = client or httpx.Client(timeout=HTTP_TIMEOUT)
    filename = f"{sanitize_paste_filename(session_name)}.txt"
    content_bytes = len(log_content.encode("utf-8"))
    attach_file = content_bytes <= DIRECT_ATTACH_LIMIT
    paste_url: str | None = None

    try:
        if not attach_file:
            paste_url = upload_to_dpaste(log_content, session_name, client=http)
        status = post_discord_webhook(
            webhook_url=webhook_url,
            log_content=log_content,
            filename=filename,
            paste_url=paste_url,
            client=http,
            attach_file=attach_file,
        )
        return SendResult(paste_url=paste_url, webhook_status=status, attached_file=attach_file)
    finally:
        if owns_client:
            http.close()
