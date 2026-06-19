"""Canonical infrastructure model used by the application."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class TruthLevel(StrEnum):
    RAW = "raw"
    INFERRED = "inferred"
    APPROVED = "approved"
    OVERRIDE = "override"


class Confidence(StrEnum):
    OBVIOUS = "obvious"
    AMBIGUOUS = "ambiguous"
    DANGEROUS = "dangerous"


class HostKind(StrEnum):
    SERVER = "server"
    VM = "vm"
    LXC = "lxc"
    DOCKER_HOST = "docker_host"
    UNKNOWN = "unknown"


@dataclass(slots=True)
class FieldProvenance:
    """Explains where a canonical field came from."""

    source: str
    rule: str
    truth_level: TruthLevel = TruthLevel.INFERRED
    confidence: Confidence = Confidence.OBVIOUS


@dataclass(slots=True)
class InterpretedField:
    """A value plus the explanation behind it."""

    value: Any
    provenance: FieldProvenance


@dataclass(slots=True)
class ConnectionProfile:
    hostname: str
    user: str | None = None
    port: int = 22
    private_key_file: str | None = None
    become: bool = False


@dataclass(slots=True)
class CanonicalHost:
    """Stable host representation consumed by TUI and actions."""

    name: str
    connection: ConnectionProfile
    groups: list[str] = field(default_factory=list)
    kind: InterpretedField = field(
        default_factory=lambda: InterpretedField(
            value=HostKind.UNKNOWN,
            provenance=FieldProvenance(
                source="default",
                rule="host_kind.default",
                truth_level=TruthLevel.INFERRED,
                confidence=Confidence.AMBIGUOUS,
            ),
        )
    )
    environment: InterpretedField | None = None
    location: InterpretedField | None = None
    owner: InterpretedField | None = None
    capabilities: list[str] = field(default_factory=list)
    raw_vars: dict[str, Any] = field(default_factory=dict)

    @property
    def display_kind(self) -> str:
        return str(self.kind.value)

    @property
    def display_environment(self) -> str:
        return str(self.environment.value) if self.environment else ""

    @property
    def display_location(self) -> str:
        return str(self.location.value) if self.location else ""


@dataclass(slots=True)
class InventorySnapshot:
    """Raw inventory plus metadata from a collection run."""

    source: str
    raw: dict[str, Any]


@dataclass(slots=True)
class CanonicalInventory:
    hosts: list[CanonicalHost]

    def by_name(self) -> dict[str, CanonicalHost]:
        return {host.name: host for host in self.hosts}
