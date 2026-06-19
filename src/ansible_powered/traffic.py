"""Local network traffic sampling."""

from __future__ import annotations

import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class NetworkCounters:
    received_bytes: int
    sent_bytes: int


@dataclass(frozen=True, slots=True)
class NetworkRates:
    download_bytes_per_second: float
    upload_bytes_per_second: float


class NetworkTrafficMonitor:
    def __init__(self) -> None:
        self._previous_counters: NetworkCounters | None = None
        self._previous_time: float | None = None

    def sample(self) -> NetworkRates | None:
        counters = read_network_counters()
        if counters is None:
            return None

        current_time = time.monotonic()
        previous_counters = self._previous_counters
        previous_time = self._previous_time
        self._previous_counters = counters
        self._previous_time = current_time

        if previous_counters is None or previous_time is None:
            return NetworkRates(0.0, 0.0)

        elapsed = current_time - previous_time
        if elapsed <= 0:
            return NetworkRates(0.0, 0.0)

        return NetworkRates(
            max(0.0, (counters.received_bytes - previous_counters.received_bytes) / elapsed),
            max(0.0, (counters.sent_bytes - previous_counters.sent_bytes) / elapsed),
        )


def read_network_counters() -> NetworkCounters | None:
    if sys.platform.startswith("linux"):
        return _read_linux_network_counters(Path("/proc/net/dev"))
    if sys.platform == "darwin":
        return _read_macos_network_counters()
    return None


def _read_linux_network_counters(path: Path) -> NetworkCounters | None:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None

    received = 0
    sent = 0
    for line in lines[2:]:
        if ":" not in line:
            continue
        name, payload = line.split(":", 1)
        if name.strip() == "lo":
            continue
        fields = payload.split()
        if len(fields) < 16:
            continue
        try:
            received += int(fields[0])
            sent += int(fields[8])
        except ValueError:
            continue

    return NetworkCounters(received, sent)


def _read_macos_network_counters() -> NetworkCounters | None:
    try:
        result = subprocess.run(
            ["netstat", "-ibn"],
            capture_output=True,
            check=False,
            text=True,
            timeout=0.5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None

    if result.returncode != 0:
        return None
    return _parse_macos_netstat(result.stdout)


def _parse_macos_netstat(output: str) -> NetworkCounters | None:
    received_by_interface: dict[str, int] = {}
    sent_by_interface: dict[str, int] = {}

    for line in output.splitlines():
        fields = line.split()
        if len(fields) < 10 or fields[0] == "Name":
            continue
        interface = fields[0]
        if interface.startswith("lo"):
            continue
        try:
            received = int(fields[6])
            sent = int(fields[9])
        except ValueError:
            continue

        received_by_interface[interface] = max(
            received,
            received_by_interface.get(interface, 0),
        )
        sent_by_interface[interface] = max(sent, sent_by_interface.get(interface, 0))

    if not received_by_interface and not sent_by_interface:
        return None
    return NetworkCounters(sum(received_by_interface.values()), sum(sent_by_interface.values()))


def format_network_rates(rates: NetworkRates | None) -> str:
    if rates is None:
        return f"DL {_format_rate_placeholder()} UL {_format_rate_placeholder()}"
    return (
        f"DL {_format_bytes_per_second(rates.download_bytes_per_second)} "
        f"UL {_format_bytes_per_second(rates.upload_bytes_per_second)}"
    )


def _format_bytes_per_second(value: float) -> str:
    units = ("B/s", "KiB/s", "MiB/s", "GiB/s")
    current = max(0.0, value)
    unit = units[0]
    for unit in units:
        if current < 1024 or unit == units[-1]:
            break
        current /= 1024

    if unit == "B/s":
        return f"{current:>5.0f} {unit}"
    if current < 10:
        return f"{current:>5.1f} {unit}"
    return f"{current:>5.0f} {unit}"


def _format_rate_placeholder() -> str:
    return f"{'n/a':>9}"
