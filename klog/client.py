"""Threaded TCP client for PS5 klog stream."""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Callable
from typing import Literal

from elf_arsenal_klogger.klog.diagnostics import _format_os_error

StatusKind = Literal["connecting", "connected", "disconnected", "error", "reconnecting"]

OnLineCallback = Callable[[str], None]
OnStatusCallback = Callable[[StatusKind, str], None]


class KlogClient:
    """Reads a plain TCP klog stream and emits decoded lines."""

    def __init__(
        self,
        host: str,
        port: int = 3232,
        *,
        on_line: OnLineCallback | None = None,
        on_status: OnStatusCallback | None = None,
        connect_timeout: float = 10.0,
        recv_size: int = 8192,
        auto_reconnect: bool = True,
        reconnect_delay: float = 2.0,
    ) -> None:
        self.host = host
        self.port = port
        self.on_line = on_line
        self.on_status = on_status
        self.connect_timeout = connect_timeout
        self.recv_size = recv_size
        self.auto_reconnect = auto_reconnect
        self.reconnect_delay = reconnect_delay

        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._sock: socket.socket | None = None
        self.lines_received = 0

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.is_running:
            return
        self._stop.clear()
        self.lines_received = 0
        self._thread = threading.Thread(target=self._run, name="KlogClient", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        sock = self._sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        self._sock = None

    def _emit_status(self, kind: StatusKind, message: str) -> None:
        if self.on_status:
            self.on_status(kind, message)

    def _emit_line(self, line: str) -> None:
        self.lines_received += 1
        if self.on_line:
            self.on_line(line)

    def _wait_before_reconnect(self) -> None:
        deadline = time.monotonic() + self.reconnect_delay
        while time.monotonic() < deadline:
            if self._stop.is_set():
                return
            time.sleep(0.1)

    def _run(self) -> None:
        while not self._stop.is_set():
            session = self._stream_once()
            if session == "stop":
                break
            if session == "closed" and self.auto_reconnect:
                self._emit_status(
                    "reconnecting",
                    "PS5 closed the klog stream — reconnecting automatically...",
                )
                self._wait_before_reconnect()
                continue
            if session == "error" and self.auto_reconnect:
                self._emit_status(
                    "reconnecting",
                    "Connection lost — retrying automatically...",
                )
                self._wait_before_reconnect()
                continue
            break

        if self._stop.is_set():
            return
        if session == "closed":
            self._emit_status(
                "disconnected",
                "Connection closed by PS5. klogsrv may restart — click Connect to resume.",
            )

    def _stream_once(self) -> Literal["stop", "closed", "error"]:
        self._emit_status("connecting", f"Connecting to {self.host}:{self.port}...")
        buffer = b""
        had_error = False
        sock: socket.socket | None = None
        try:
            sock = socket.create_connection((self.host, self.port), timeout=self.connect_timeout)
            self._sock = sock
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            sock.settimeout(None)
            self._emit_status(
                "connected",
                f"Connected to {self.host}:{self.port} — waiting for log data...",
            )
            while not self._stop.is_set():
                try:
                    chunk = sock.recv(self.recv_size)
                except OSError as exc:
                    if not self._stop.is_set():
                        had_error = True
                        self._emit_status("error", _format_os_error(exc))
                    return "stop" if self._stop.is_set() else "error"
                if not chunk:
                    return "stop" if self._stop.is_set() else "closed"
                buffer += chunk
                while b"\n" in buffer:
                    raw, buffer = buffer.split(b"\n", 1)
                    line = raw.decode("utf-8", errors="replace")
                    self._emit_line(line)
            return "stop"
        except OSError as exc:
            if not self._stop.is_set():
                had_error = True
                self._emit_status("error", _format_os_error(exc))
            return "stop" if self._stop.is_set() else "error"
        finally:
            if buffer and not self._stop.is_set() and not had_error:
                line = buffer.decode("utf-8", errors="replace")
                self._emit_line(line)
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
            self._sock = None
