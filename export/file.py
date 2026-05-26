"""File export helpers."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path


def sanitize_filename(name: str) -> str:
    """Return a filesystem-safe session name fragment."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", name.strip())
    cleaned = re.sub(r"\s+", "-", cleaned)
    cleaned = re.sub(r"-+", "-", cleaned).strip("-")
    return cleaned or "klog-session"


def build_log_document(
    *,
    session_name: str,
    ps5_ip: str,
    lines: list[str],
    captured_at: datetime | None = None,
) -> str:
    """Build the full log text with a metadata header."""
    when = captured_at or datetime.now(UTC)
    header = (
        "# Elf Arsenal Klog\n"
        f"# Session: {session_name}\n"
        f"# PS5: {ps5_ip}\n"
        f"# Captured: {when.isoformat()}\n"
        "# ---\n"
    )
    body = "\n".join(lines)
    if body:
        return f"{header}\n{body}"
    return header


def default_download_filename(session_name: str, captured_at: datetime | None = None) -> str:
    """Return a default download filename for a session."""
    when = captured_at or datetime.now(UTC)
    stamp = when.strftime("%Y%m%d-%H%M%S")
    safe = sanitize_filename(session_name)
    return f"{safe}_{stamp}.txt"


def save_log_file(path: Path, content: str) -> None:
    """Write log content to disk."""
    path.write_text(content, encoding="utf-8")
