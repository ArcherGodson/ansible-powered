"""Host status collection."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from enum import StrEnum

from .models import CanonicalHost
from .settings import DEFAULT_SLOW_HOST_THRESHOLD_SECONDS, DEFAULT_STATUS_TIMEOUT_SECONDS


class HostStatus(StrEnum):
    UNKNOWN = "unknown"
    ONLINE = "online"
    SLOW = "slow"
    OFFLINE = "offline"
    ERROR = "error"


STATUS_DOT = {
    HostStatus.UNKNOWN: "●",
    HostStatus.ONLINE: "●",
    HostStatus.SLOW: "●",
    HostStatus.OFFLINE: "●",
    HostStatus.ERROR: "●",
}

STATUS_STYLE = {
    HostStatus.UNKNOWN: "grey50",
    HostStatus.ONLINE: "green",
    HostStatus.SLOW: "yellow",
    HostStatus.OFFLINE: "red",
    HostStatus.ERROR: "orange3",
}


@dataclass(slots=True)
class HostStatusResult:
    status: HostStatus
    message: str = ""
    duration_seconds: float | None = None


async def check_host_status(
    host: CanonicalHost,
    timeout: float = DEFAULT_STATUS_TIMEOUT_SECONDS,
    slow_threshold: float = DEFAULT_SLOW_HOST_THRESHOLD_SECONDS,
) -> HostStatusResult:
    started_at = time.monotonic()
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host.connection.hostname, host.connection.port),
            timeout=timeout,
        )
        writer.close()
        await writer.wait_closed()
    except TimeoutError:
        return HostStatusResult(HostStatus.OFFLINE, "connection timed out")
    except OSError as exc:
        return HostStatusResult(HostStatus.ERROR, str(exc))
    except Exception as exc:
        return HostStatusResult(HostStatus.ERROR, str(exc))

    duration = time.monotonic() - started_at
    status = classify_successful_status(duration, slow_threshold)
    return HostStatusResult(status, duration_seconds=duration)


def classify_successful_status(duration_seconds: float, slow_threshold: float) -> HostStatus:
    if slow_threshold > 0 and duration_seconds >= slow_threshold:
        return HostStatus.SLOW
    return HostStatus.ONLINE
