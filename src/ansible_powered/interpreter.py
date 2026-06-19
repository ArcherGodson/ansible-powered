"""Interpret raw Ansible inventory into the canonical model."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from .models import (
    CanonicalHost,
    CanonicalInventory,
    Confidence,
    ConnectionProfile,
    FieldProvenance,
    HostKind,
    InterpretedField,
    InventorySnapshot,
    TruthLevel,
)


ENVIRONMENT_KEYS = ("environment", "env", "stage", "cluster")
LOCATION_KEYS = ("location", "site", "datacenter", "dc")
OWNER_KEYS = ("owner", "team", "responsible_team")


def interpret_inventory(snapshot: InventorySnapshot) -> CanonicalInventory:
    hostvars = _hostvars(snapshot.raw)
    memberships = _group_memberships(snapshot.raw)

    hosts = []
    for name in sorted(hostvars):
        raw_vars = hostvars[name]
        groups = sorted(memberships.get(name, []))
        hosts.append(_interpret_host(name, raw_vars, groups))

    return CanonicalInventory(hosts=hosts)


def _hostvars(raw: dict[str, Any]) -> dict[str, dict[str, Any]]:
    meta = raw.get("_meta")
    if not isinstance(meta, dict):
        return {}

    hostvars = meta.get("hostvars")
    if not isinstance(hostvars, dict):
        return {}

    return {
        str(host): vars_
        for host, vars_ in hostvars.items()
        if isinstance(vars_, dict)
    }


def _group_memberships(raw: dict[str, Any]) -> dict[str, set[str]]:
    memberships: dict[str, set[str]] = defaultdict(set)

    for group_name, group_data in raw.items():
        if group_name == "_meta" or not isinstance(group_data, dict):
            continue

        for host in group_data.get("hosts", []) or []:
            memberships[str(host)].add(str(group_name))

        for child in group_data.get("children", []) or []:
            child_data = raw.get(child)
            if not isinstance(child_data, dict):
                continue
            for host in child_data.get("hosts", []) or []:
                memberships[str(host)].add(str(group_name))

    return memberships


def _interpret_host(name: str, raw_vars: dict[str, Any], groups: list[str]) -> CanonicalHost:
    connection = ConnectionProfile(
        hostname=str(raw_vars.get("ansible_host") or name),
        user=_optional_str(raw_vars.get("ansible_user")),
        port=int(raw_vars.get("ansible_port") or 22),
        private_key_file=_optional_str(raw_vars.get("ansible_ssh_private_key_file")),
        become=bool(raw_vars.get("ansible_become", False)),
    )

    kind = _infer_kind(raw_vars, groups)
    capabilities = _infer_capabilities(raw_vars, groups, kind)

    return CanonicalHost(
        name=name,
        connection=connection,
        groups=groups,
        kind=kind,
        environment=_first_field(raw_vars, ENVIRONMENT_KEYS, "environment"),
        location=_first_field(raw_vars, LOCATION_KEYS, "location"),
        owner=_first_field(raw_vars, OWNER_KEYS, "owner"),
        capabilities=capabilities,
        raw_vars=raw_vars,
    )


def _optional_str(value: Any) -> str | None:
    if value is None:
        return None
    return str(value)


def _first_field(raw_vars: dict[str, Any], keys: tuple[str, ...], field_name: str) -> InterpretedField | None:
    for index, key in enumerate(keys):
        if key in raw_vars and raw_vars[key] is not None:
            confidence = Confidence.OBVIOUS if index == 0 else Confidence.AMBIGUOUS
            return InterpretedField(
                value=raw_vars[key],
                provenance=FieldProvenance(
                    source=f"hostvar.{key}",
                    rule=f"fields.{field_name}.from.{key}",
                    truth_level=TruthLevel.INFERRED,
                    confidence=confidence,
                ),
            )
    return None


def _infer_kind(raw_vars: dict[str, Any], groups: list[str]) -> InterpretedField:
    lowered_groups = {group.lower() for group in groups}
    virtualization = str(raw_vars.get("virtualization_type", "")).lower()

    if "lxc" in lowered_groups or virtualization == "lxc":
        return _kind_field(HostKind.LXC, "host_kind.lxc", "group_or_virtualization_type")

    if "docker_hosts" in lowered_groups or "docker" in lowered_groups:
        return _kind_field(HostKind.DOCKER_HOST, "host_kind.docker_host", "group")

    if "vms" in lowered_groups or "vm" in lowered_groups or virtualization in {"kvm", "qemu", "vmware"}:
        return _kind_field(HostKind.VM, "host_kind.vm", "group_or_virtualization_type")

    if "servers" in lowered_groups or "baremetal" in lowered_groups:
        return _kind_field(HostKind.SERVER, "host_kind.server", "group")

    return _kind_field(
        HostKind.UNKNOWN,
        "host_kind.default",
        "default",
        confidence=Confidence.AMBIGUOUS,
    )


def _kind_field(
    kind: HostKind,
    rule: str,
    source: str,
    confidence: Confidence = Confidence.OBVIOUS,
) -> InterpretedField:
    return InterpretedField(
        value=kind,
        provenance=FieldProvenance(
            source=source,
            rule=rule,
            truth_level=TruthLevel.INFERRED,
            confidence=confidence,
        ),
    )


def _infer_capabilities(raw_vars: dict[str, Any], groups: list[str], kind: InterpretedField) -> list[str]:
    capabilities = {"ssh"}
    lowered_groups = {group.lower() for group in groups}

    if kind.value == HostKind.DOCKER_HOST or "docker" in lowered_groups or raw_vars.get("docker_host"):
        capabilities.add("docker")

    if kind.value == HostKind.LXC or "lxc" in lowered_groups or raw_vars.get("lxc_host"):
        capabilities.add("lxc")

    return sorted(capabilities)
