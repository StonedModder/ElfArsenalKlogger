"""Connection diagnostics for PS5 klog troubleshooting."""

from __future__ import annotations

import socket
from dataclasses import dataclass

DEFAULT_KLOG_PORT = 3232
ELF_ARSENAL_WEB_PORT = 6969


@dataclass(frozen=True)
class PortProbeResult:
    host: str
    port: int
    reachable: bool
    detail: str


def _format_os_error(exc: OSError) -> str:
    winerror = getattr(exc, "winerror", None)
    if winerror == 10061:
        return (
            "Connection refused — nothing is listening on this port. "
            "Enable klogsrv in Elf Arsenal Settings → Background services, then reboot "
            "or reload Elf Arsenal."
        )
    if winerror == 10060:
        return "Connection timed out — check the PS5 IP and that your PC is on the same LAN."
    if winerror == 10065:
        return "No route to host — the PS5 IP may be wrong or unreachable from this PC."
    return str(exc)


def probe_tcp_port(host: str, port: int, timeout: float = 3.0) -> PortProbeResult:
    """Try opening a TCP connection and report whether the port accepts clients."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect((host, port))
    except OSError as exc:
        result = PortProbeResult(
            host=host, port=port, reachable=False, detail=_format_os_error(exc)
        )
    else:
        result = PortProbeResult(
            host=host,
            port=port,
            reachable=True,
            detail="Port is open and accepting connections.",
        )
    finally:
        sock.close()
    return result


def diagnose_klog_connection(
    host: str, klog_port: int = DEFAULT_KLOG_PORT
) -> list[PortProbeResult]:
    """Probe klog and Elf Arsenal web ports to help narrow down setup issues."""
    return [
        probe_tcp_port(host, ELF_ARSENAL_WEB_PORT),
        probe_tcp_port(host, klog_port),
    ]


def format_diagnosis(results: list[PortProbeResult]) -> str:
    """Return a user-facing troubleshooting summary."""
    lines = ["Connection diagnostics:", ""]
    for result in results:
        label = "Elf Arsenal web UI" if result.port == ELF_ARSENAL_WEB_PORT else "klogsrv (klog)"
        state = "OK" if result.reachable else "FAILED"
        lines.append(f"- {label} ({result.host}:{result.port}): {state}")
        lines.append(f"  {result.detail}")
        lines.append("")

    web_ok = any(r.port == ELF_ARSENAL_WEB_PORT and r.reachable for r in results)
    klog_ok = any(r.port == DEFAULT_KLOG_PORT and r.reachable for r in results)

    if not web_ok and not klog_ok:
        lines.append(
            "Neither port responded. Confirm Elf Arsenal is loaded on the PS5, the IP is "
            "correct, and both devices are on the same network."
        )
    elif web_ok and not klog_ok:
        host = results[0].host
        lines.append(
            "Elf Arsenal appears to be running, but klogsrv is not listening. Open "
            f"http://{host}:6969/ → Settings → Background services → enable klogsrv, "
            "then reboot the PS5 or reload Elf Arsenal."
        )
    elif klog_ok:
        lines.append(
            "Port 3232 is open. If logs still do not appear, reproduce the issue on the "
            "PS5 — klog only streams when the console is writing kernel messages."
        )

    return "\n".join(lines).strip()
