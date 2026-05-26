"""Discord integration."""

from elf_arsenal_klogger.discord.send import (
    DiscordSendError,
    SendResult,
    send_to_discord,
    upload_to_dpaste,
)

__all__ = ["DiscordSendError", "SendResult", "send_to_discord", "upload_to_dpaste"]
