"""Application configuration."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

DEFAULT_PORT = 3232
APP_NAME = "Elf Arsenal Klog Monitor"
SETTINGS_DIR = Path(os.environ.get("APPDATA", Path.home())) / "ElfArsenalKlogger"
SETTINGS_FILE = SETTINGS_DIR / "settings.json"


def _read_toml_webhook(path: Path) -> str | None:
    if not path.is_file():
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#") or "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        if key.strip() == "discord_webhook_url":
            return value.strip().strip('"').strip("'")
    return None


def _load_embedded_webhook() -> str:
    try:
        from elf_arsenal_klogger import _build_config

        return getattr(_build_config, "DISCORD_WEBHOOK_URL", "") or ""
    except ImportError:
        return ""


def _config_search_paths() -> list[Path]:
    paths: list[Path] = []
    if getattr(sys, "frozen", False):
        paths.append(Path(sys.executable).parent / "config.toml")
    paths.append(Path.cwd() / "config.toml")
    paths.append(Path(__file__).resolve().parents[2] / "config.toml")
    return paths


def load_discord_webhook_url() -> str:
    """Resolve webhook URL: env var, config.toml, then build-time embed."""
    env_url = os.environ.get("ELFARSENAL_KLOG_WEBHOOK", "").strip()
    if env_url:
        return env_url
    for path in _config_search_paths():
        url = _read_toml_webhook(path)
        if url:
            return url
    return _load_embedded_webhook()


def default_session_name() -> str:
    from datetime import datetime

    stamp = datetime.now().strftime("%Y%m%d")
    return f"elf-arsenal-klog-{stamp}"


def load_settings() -> dict[str, Any]:
    import json

    if not SETTINGS_FILE.is_file():
        return {}
    try:
        return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def save_settings(data: dict[str, Any]) -> None:
    import json

    SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
