"""CustomTkinter GUI for Elf Arsenal Klog Monitor."""

from __future__ import annotations

import ipaddress
import queue
import re
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from elf_arsenal_klogger.config import (
    APP_NAME,
    DEFAULT_PORT,
    default_session_name,
    load_discord_webhook_url,
    load_settings,
    save_settings,
)
from elf_arsenal_klogger.discord.send import DiscordSendError, send_to_discord
from elf_arsenal_klogger.export.clipboard import copy_to_clipboard
from elf_arsenal_klogger.export.file import (
    build_log_document,
    default_download_filename,
    save_log_file,
)
from elf_arsenal_klogger.klog.client import KlogClient, StatusKind
from elf_arsenal_klogger.klog.diagnostics import diagnose_klog_connection, format_diagnosis

HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)(?!-)[a-zA-Z0-9-]{1,63}(?<!-)(\.(?!-)[a-zA-Z0-9-]{1,63}(?<!-))*$"
)


def validate_host(value: str) -> bool:
    value = value.strip()
    if not value:
        return False
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return bool(HOSTNAME_RE.match(value))


class KlogApp(ctk.CTk):
    """Main application window."""

    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title(APP_NAME)
        self.geometry("980x720")
        self.minsize(820, 560)

        self._client: KlogClient | None = None
        self._lines: list[str] = []
        self._paused = False
        self._auto_scroll = tk.BooleanVar(value=True)
        self._filter_text = tk.StringVar(value="")
        self._events: queue.Queue[tuple[str, object]] = queue.Queue()
        self._webhook_url = load_discord_webhook_url()
        self._sending = False

        settings = load_settings()
        self._ps5_ip = tk.StringVar(value=settings.get("ps5_ip", ""))
        self._session_name = tk.StringVar(
            value=settings.get("session_name", default_session_name())
        )
        self._status_text = tk.StringVar(value="Disconnected")
        self._status_color = "#888888"

        self._build_ui()
        self._poll_events()

    def _build_ui(self) -> None:
        top = ctk.CTkFrame(self)
        top.pack(fill="x", padx=12, pady=(12, 6))

        ctk.CTkLabel(top, text="PS5 IP:").grid(row=0, column=0, padx=(8, 4), pady=8, sticky="w")
        self._ip_entry = ctk.CTkEntry(top, textvariable=self._ps5_ip, width=180)
        self._ip_entry.grid(row=0, column=1, padx=4, pady=8, sticky="w")

        ctk.CTkLabel(top, text="Session:").grid(row=0, column=2, padx=(16, 4), pady=8, sticky="w")
        self._session_entry = ctk.CTkEntry(top, textvariable=self._session_name, width=260)
        self._session_entry.grid(row=0, column=3, padx=4, pady=8, sticky="ew")

        self._connect_btn = ctk.CTkButton(
            top, text="Connect", width=100, command=self._toggle_connection
        )
        self._connect_btn.grid(row=0, column=4, padx=(16, 8), pady=8)

        top.grid_columnconfigure(3, weight=1)

        status_row = ctk.CTkFrame(self)
        status_row.pack(fill="x", padx=12, pady=(0, 6))
        self._status_label = ctk.CTkLabel(
            status_row,
            textvariable=self._status_text,
            text_color=self._status_color,
            anchor="w",
        )
        self._status_label.pack(side="left", padx=8, pady=6)

        controls = ctk.CTkFrame(self)
        controls.pack(fill="x", padx=12, pady=(0, 6))

        self._pause_btn = ctk.CTkButton(
            controls, text="Pause", width=90, command=self._toggle_pause
        )
        self._pause_btn.pack(side="left", padx=(8, 4), pady=8)
        ctk.CTkButton(controls, text="Clear", width=90, command=self._clear_log).pack(
            side="left", padx=4, pady=8
        )
        ctk.CTkCheckBox(
            controls, text="Auto-scroll", variable=self._auto_scroll
        ).pack(side="left", padx=(16, 8), pady=8)
        ctk.CTkLabel(controls, text="Filter:").pack(side="left", padx=(8, 4), pady=8)
        filter_entry = ctk.CTkEntry(controls, textvariable=self._filter_text, width=220)
        filter_entry.pack(side="left", padx=4, pady=8)
        filter_entry.bind("<KeyRelease>", lambda _event: self._refresh_view())

        actions = ctk.CTkFrame(self)
        actions.pack(fill="x", padx=12, pady=(0, 6))
        ctk.CTkButton(actions, text="Copy to clipboard", command=self._copy_log).pack(
            side="left", padx=(8, 4), pady=8
        )
        ctk.CTkButton(actions, text="Download .txt", command=self._save_log).pack(
            side="left", padx=4, pady=8
        )
        self._discord_btn = ctk.CTkButton(
            actions,
            text="Send to Discord",
            command=self._send_discord,
        )
        self._discord_btn.pack(side="left", padx=4, pady=8)
        ctk.CTkButton(actions, text="Diagnose", width=90, command=self._run_diagnostics).pack(
            side="left", padx=4, pady=8
        )
        if not self._webhook_url:
            self._discord_btn.configure(state="disabled")

        self._log_box = ctk.CTkTextbox(self, font=ctk.CTkFont(family="Consolas", size=12))
        self._log_box.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self._log_box.configure(state="disabled")

    def _set_status(self, kind: StatusKind | str, message: str) -> None:
        colors = {
            "connecting": "#f0ad4e",
            "connected": "#5cb85c",
            "disconnected": "#888888",
            "error": "#d9534f",
            "reconnecting": "#f0ad4e",
        }
        self._status_color = colors.get(kind, "#888888")
        self._status_text.set(message)
        self._status_label.configure(text_color=self._status_color)

    def _run_diagnostics(self) -> None:
        host = self._ps5_ip.get().strip()
        if not validate_host(host):
            messagebox.showerror(APP_NAME, "Enter a valid PS5 IP address or hostname first.")
            return
        self._set_status("connecting", f"Diagnosing {host}...")
        results = diagnose_klog_connection(host)
        summary = format_diagnosis(results)
        self._set_status("disconnected", "Diagnostics complete — see dialog")
        messagebox.showinfo(f"{APP_NAME} — Diagnostics", summary)

    def _toggle_connection(self) -> None:
        if self._client and self._client.is_running:
            self._disconnect()
            return
        host = self._ps5_ip.get().strip()
        if not validate_host(host):
            messagebox.showerror(APP_NAME, "Enter a valid PS5 IP address or hostname.")
            return
        save_settings(
            {
                "ps5_ip": host,
                "session_name": self._session_name.get().strip() or default_session_name(),
            }
        )
        self._client = KlogClient(
            host,
            DEFAULT_PORT,
            on_line=lambda line: self._events.put(("line", line)),
            on_status=lambda kind, msg: self._events.put(("status", (kind, msg))),
        )
        self._client.start()
        self._connect_btn.configure(text="Disconnect")

    def _disconnect(self) -> None:
        if self._client:
            self._client.stop()
            self._client = None
        self._connect_btn.configure(text="Connect")
        self._set_status("disconnected", "Disconnected")

    def _toggle_pause(self) -> None:
        self._paused = not self._paused
        self._pause_btn.configure(text="Resume" if self._paused else "Pause")
        if not self._paused:
            self._refresh_view()
        self._update_line_count_status()

    def _clear_log(self) -> None:
        self._lines.clear()
        self._refresh_view()

    def _append_line(self, line: str) -> None:
        self._lines.append(line)
        if self._paused:
            self._update_line_count_status()
            return
        needle = self._filter_text.get().strip().lower()
        if needle and needle not in line.lower():
            self._update_line_count_status()
            return
        self._log_box.configure(state="normal")
        self._log_box.insert("end", line + "\n")
        if self._auto_scroll.get():
            self._log_box.see("end")
        self._log_box.configure(state="disabled")
        self._update_line_count_status()

    def _update_line_count_status(self) -> None:
        if not (self._client and self._client.is_running):
            return
        count = len(self._lines)
        if count == 0:
            detail = "waiting for log data — reproduce the issue on the PS5"
        else:
            detail = f"{count} lines captured — still listening"
        host = self._ps5_ip.get().strip()
        self._set_status(
            "connected",
            f"Connected to {host}:{DEFAULT_PORT} — {detail}",
        )

    def _refresh_view(self) -> None:
        needle = self._filter_text.get().strip().lower()
        self._log_box.configure(state="normal")
        self._log_box.delete("1.0", "end")
        for line in self._lines:
            if needle and needle not in line.lower():
                continue
            self._log_box.insert("end", line + "\n")
        if self._auto_scroll.get():
            self._log_box.see("end")
        self._log_box.configure(state="disabled")

    def _current_document(self) -> str:
        session = self._session_name.get().strip() or default_session_name()
        return build_log_document(
            session_name=session,
            ps5_ip=self._ps5_ip.get().strip() or "unknown",
            lines=self._lines,
        )

    def _connection_status_kind(self) -> str:
        if self._client and self._client.is_running:
            return "connected"
        return "disconnected"

    def _copy_log(self) -> None:
        if not self._lines:
            messagebox.showwarning(APP_NAME, "No log lines captured yet.")
            return
        try:
            copy_to_clipboard(self._current_document())
            self._set_status(self._connection_status_kind(), "Copied to clipboard")
        except Exception as exc:  # noqa: BLE001 — surface clipboard failures to user
            messagebox.showerror(APP_NAME, f"Clipboard copy failed: {exc}")

    def _save_log(self) -> None:
        if not self._lines:
            messagebox.showwarning(APP_NAME, "No log lines captured yet.")
            return
        session = self._session_name.get().strip() or default_session_name()
        initial = default_download_filename(session)
        path = filedialog.asksaveasfilename(
            title="Save klog",
            defaultextension=".txt",
            initialfile=initial,
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            save_log_file(Path(path), self._current_document())
            self._set_status(self._connection_status_kind(), f"Saved to {Path(path).name}")
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"Save failed: {exc}")

    def _send_discord(self) -> None:
        if self._sending:
            return
        if not self._webhook_url:
            messagebox.showwarning(APP_NAME, "Discord webhook is not configured in this build.")
            return
        if not self._lines:
            messagebox.showwarning(APP_NAME, "No log lines captured yet.")
            return
        session = self._session_name.get().strip() or default_session_name()
        content = self._current_document()

        self._sending = True
        self._discord_btn.configure(state="disabled", text="Sending...")
        self._set_status("connecting", "Uploading log and posting to Discord...")

        def worker() -> None:
            try:
                result = send_to_discord(
                    webhook_url=self._webhook_url,
                    session_name=session,
                    log_content=content,
                )
                self._events.put(("discord_ok", result))
            except DiscordSendError as exc:
                self._events.put(("discord_err", str(exc)))

        threading.Thread(target=worker, name="DiscordSend", daemon=True).start()

    def _poll_events(self) -> None:
        while True:
            try:
                kind, payload = self._events.get_nowait()
            except queue.Empty:
                break
            if kind == "line":
                self._append_line(str(payload))
            elif kind == "status":
                status_kind, message = payload  # type: ignore[misc]
                self._set_status(status_kind, message)
                if status_kind in ("disconnected", "error"):
                    self._connect_btn.configure(text="Connect")
                if status_kind == "error" and not (self._client and self._client.is_running):
                    host = self._ps5_ip.get().strip()
                    if validate_host(host):
                        hint = format_diagnosis(diagnose_klog_connection(host))
                        messagebox.showerror(
                            APP_NAME,
                            f"{message}\n\n{hint}",
                        )
            elif kind == "discord_ok":
                self._sending = False
                self._discord_btn.configure(state="normal", text="Send to Discord")
                result = payload  # type: ignore[assignment]
                if result.attached_file:
                    msg = "Log file attached in Discord."
                else:
                    msg = f"Log uploaded to paste.\n\n{result.paste_url}"
                status_msg = f"Posted to Discord — {msg.splitlines()[0]}"
                self._set_status(self._connection_status_kind(), status_msg)
                messagebox.showinfo(APP_NAME, msg)
            elif kind == "discord_err":
                self._sending = False
                self._discord_btn.configure(state="normal", text="Send to Discord")
                self._set_status("error", str(payload))
                messagebox.showerror(APP_NAME, str(payload))

        self.after(100, self._poll_events)

    def destroy(self) -> None:
        self._disconnect()
        super().destroy()


def run_app() -> None:
    """Launch the GUI application."""
    app = KlogApp()
    app.mainloop()
