"""Host table view helpers."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import groupby
from collections.abc import Mapping
from .facts import FACT_DEFINITIONS, HostFacts
from .models import CanonicalHost
from .settings import ViewSettings


FACT_FIELD_NAMES = tuple(definition.key for definition in FACT_DEFINITIONS)
FACT_FIELDS = tuple(f"fact:{name}" for name in FACT_FIELD_NAMES)
FIELD_ORDER = (
    "host",
    "address",
    "user",
    "kind",
    "env",
    "location",
    "capabilities",
    "groups",
    *FACT_FIELDS,
)

FIELD_LABELS = {
    "host": "Host",
    "address": "Address",
    "user": "User",
    "kind": "Kind",
    "env": "Env",
    "location": "Location",
    "capabilities": "Capabilities",
    "groups": "Groups",
    "fact:hostname": "Fact Hostname",
    "fact:kernel": "Kernel",
    "fact:uptime": "Uptime",
    "fact:load": "Load",
    "fact:memory": "Memory",
    "fact:root_fs": "Root FS",
    "fact:reboot_required": "RR",
    "fact:os_pretty_name": "OS",
    "fact:outdated_packages": "Outdated",
    "fact:private_ipv4": "Private IPv4",
    "fact:docker_ipv4": "Docker IPv4",
    "fact:external_ipv4": "External IPv4",
    "fact:passwordless_sudo": "Passwordless Sudo",
    "fact:ssh_password_authentication": "SSH Password Auth",
    "fact:ssh_permit_root_login": "SSH Root Login",
    "fact:docker_version": "Docker",
    "fact:nginx_present": "Nginx?",
    "fact:nginx_enabled": "Nginx Enabled",
    "fact:nginx_version": "Nginx",
    "fact:python_version": "Python",
    "fact:node_version": "Node",
    "fact:postgres_version": "Postgres",
    "fact:redis_version": "Redis",
    "fact:stack_summary": "Stack",
}

for fact_name in FACT_FIELD_NAMES:
    field_name = f"fact:{fact_name}"
    FIELD_LABELS.setdefault(field_name, fact_name.replace("_", " ").title())

ALWAYS_VISIBLE_FIELDS = {"host", "address"}
DEFAULT_VISIBLE_FIELDS = ["host", "address"]


@dataclass(slots=True)
class HostRow:
    host: CanonicalHost | None
    key: str
    values: tuple[str, str, str, str, str, str, str]
    is_group: bool = False


def next_field(current: str) -> str:
    try:
        index = FIELD_ORDER.index(current)
    except ValueError:
        return FIELD_ORDER[0]
    return FIELD_ORDER[(index + 1) % len(FIELD_ORDER)]


def visible_fields(
    hosts: list[CanonicalHost],
    settings: ViewSettings,
    facts_by_host: Mapping[str, HostFacts] | None = None,
) -> list[str]:
    if settings.selected_fields:
        return _valid_selected_fields(settings.selected_fields)

    return DEFAULT_VISIBLE_FIELDS


def hidden_common_fields(
    hosts: list[CanonicalHost],
    settings: ViewSettings,
    facts_by_host: Mapping[str, HostFacts] | None = None,
) -> dict[str, str]:
    return {}


def build_host_rows(
    hosts: list[CanonicalHost],
    settings: ViewSettings,
    facts_by_host: Mapping[str, HostFacts] | None = None,
) -> list[HostRow]:
    sorted_hosts = sorted(
        hosts,
        key=lambda host: _sort_key(host, settings.sort_field, settings, facts_by_host),
        reverse=settings.sort_reverse,
    )

    if not settings.group_enabled:
        return [_host_row(host, key=f"host::{host.name}") for host in sorted_hosts]

    expanded = _expand_grouped_hosts(sorted_hosts, settings, facts_by_host)
    rows: list[HostRow] = []
    for group_value, group_hosts_iter in groupby(expanded, key=lambda item: item[0]):
        group_hosts = [item[1] for item in group_hosts_iter]
        rows.append(
            HostRow(
                host=None,
                key=f"group::{settings.group_field}::{group_value}",
                values=(f"{group_value} ({len(group_hosts)})", "", "", "", "", "", ""),
                is_group=True,
            )
        )
        for host in group_hosts:
            rows.append(_host_row(host, key=f"host::{group_value}::{host.name}"))

    return rows


def host_field_value(
    host: CanonicalHost,
    field: str,
    settings: ViewSettings | None = None,
    facts_by_host: Mapping[str, HostFacts] | None = None,
) -> str:
    if field.startswith("fact:"):
        return _fact_field_value(host, field, facts_by_host)

    match field:
        case "host":
            return host.name
        case "address":
            return host.connection.hostname
        case "user":
            return host.connection.user or ""
        case "kind":
            return host.display_kind
        case "env":
            return host.display_environment
        case "location":
            return host.display_location
        case "capabilities":
            return ", ".join(host.capabilities)
        case "groups":
            groups = _display_groups(host.groups, settings)
            return ", ".join(groups)
        case _:
            return host.name


def _host_row(host: CanonicalHost, key: str) -> HostRow:
    return HostRow(
        host=host,
        key=key,
        values=(
            host.name,
            host.connection.hostname,
            host.connection.user or "",
            host.display_kind,
            host.display_environment,
            host.display_location,
            ", ".join(host.capabilities),
        ),
    )


def _sort_key(
    host: CanonicalHost,
    field: str,
    settings: ViewSettings,
    facts_by_host: Mapping[str, HostFacts] | None,
) -> tuple[str, str]:
    return (host_field_value(host, field, settings, facts_by_host).lower(), host.name.lower())


def _expand_grouped_hosts(
    hosts: list[CanonicalHost],
    settings: ViewSettings,
    facts_by_host: Mapping[str, HostFacts] | None,
) -> list[tuple[str, CanonicalHost]]:
    expanded: list[tuple[str, CanonicalHost]] = []
    for host in hosts:
        for value in _group_values(host, settings, facts_by_host):
            expanded.append((value, host))

    return sorted(expanded, key=lambda item: (item[0].lower(), _sort_key(item[1], settings.sort_field, settings, facts_by_host)))


def _group_values(
    host: CanonicalHost,
    settings: ViewSettings,
    facts_by_host: Mapping[str, HostFacts] | None,
) -> list[str]:
    if settings.group_field == "groups":
        groups = _display_groups(host.groups, settings)
        return groups or ["<ungrouped>"]

    value = host_field_value(host, settings.group_field, settings, facts_by_host)
    return [value or "<empty>"]


def _display_groups(groups: list[str], settings: ViewSettings | None) -> list[str]:
    if settings is None or not settings.hide_ignored_groups:
        return groups

    ignored = {group.lower() for group in settings.ignored_groups}
    return [group for group in groups if group.lower() not in ignored]


def _is_informative(
    hosts: list[CanonicalHost],
    field: str,
    settings: ViewSettings,
    facts_by_host: Mapping[str, HostFacts] | None,
) -> bool:
    values = [value for value in _field_values(hosts, field, settings, facts_by_host) if value]
    return len(set(values)) > 1


def _field_values(
    hosts: list[CanonicalHost],
    field: str,
    settings: ViewSettings,
    facts_by_host: Mapping[str, HostFacts] | None,
) -> list[str]:
    return [host_field_value(host, field, settings, facts_by_host) for host in hosts]


def _fact_field_value(
    host: CanonicalHost,
    field: str,
    facts_by_host: Mapping[str, HostFacts] | None,
) -> str:
    if facts_by_host is None:
        return ""
    facts = facts_by_host.get(host.name)
    if facts is None or facts.error:
        return ""
    return facts.values.get(field.removeprefix("fact:"), "")


def _valid_selected_fields(fields: list[str]) -> list[str]:
    valid = set(FIELD_ORDER)
    selected = [field for field in fields if field in valid]
    return selected or DEFAULT_VISIBLE_FIELDS
