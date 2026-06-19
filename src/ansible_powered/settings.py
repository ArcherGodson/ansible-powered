"""Persistent user settings."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


CONFIG_DIR_ENV = "ANSIBLE_POWERED_CONFIG_DIR"
SETTINGS_VERSION = 9
DEFAULT_IGNORED_GROUPS = ("all", "ungrouped")
DEFAULT_SORT_FIELD = "host"
DEFAULT_GROUP_FIELD = "groups"
DEFAULT_STATUS_TIMEOUT_SECONDS = 1.5
DEFAULT_SLOW_HOST_THRESHOLD_SECONDS = 0.75
DEFAULT_STATUS_REFRESH_INTERVAL_SECONDS = 30.0
DEFAULT_HOST_POLL_CONCURRENCY = 32
DEFAULT_FACT_CACHE_TTL_SECONDS = 60.0
DEFAULT_FACT_COLLECTION_TIMEOUT_SECONDS = 0.0
DEFAULT_FACT_COLLECTION_CONCURRENCY = 8
DEFAULT_SSH_CONNECT_TIMEOUT_SECONDS = 3.0
DEFAULT_RAW_VALUE_LIMIT = 600
DEFAULT_HOST_DETAILS_DEBOUNCE_SECONDS = 0.08
DEFAULT_NETWORK_TRAFFIC_REFRESH_INTERVAL_SECONDS = 1.0
DEFAULT_FACT_GROUPS = ("base", "packages", "network", "security", "stack")
AVAILABLE_FACT_GROUPS = (*DEFAULT_FACT_GROUPS, "storage")


@dataclass(slots=True)
class ViewSettings:
    settings_version: int = SETTINGS_VERSION
    group_enabled: bool = False
    group_field: str = DEFAULT_GROUP_FIELD
    sort_field: str = DEFAULT_SORT_FIELD
    sort_reverse: bool = False
    hide_ignored_groups: bool = True
    status_enabled: bool = False
    status_progress_enabled: bool = True
    status_timeout_seconds: float = DEFAULT_STATUS_TIMEOUT_SECONDS
    slow_host_threshold_seconds: float = DEFAULT_SLOW_HOST_THRESHOLD_SECONDS
    status_refresh_interval_seconds: float = DEFAULT_STATUS_REFRESH_INTERVAL_SECONDS
    host_poll_concurrency: int = DEFAULT_HOST_POLL_CONCURRENCY
    fact_cache_ttl_seconds: float = DEFAULT_FACT_CACHE_TTL_SECONDS
    fact_collection_timeout_seconds: float = DEFAULT_FACT_COLLECTION_TIMEOUT_SECONDS
    fact_collection_concurrency: int = DEFAULT_FACT_COLLECTION_CONCURRENCY
    ssh_connect_timeout_seconds: float = DEFAULT_SSH_CONNECT_TIMEOUT_SECONDS
    raw_value_limit: int = DEFAULT_RAW_VALUE_LIMIT
    host_details_debounce_seconds: float = DEFAULT_HOST_DETAILS_DEBOUNCE_SECONDS
    network_traffic_enabled: bool = True
    network_traffic_refresh_interval_seconds: float = DEFAULT_NETWORK_TRAFFIC_REFRESH_INTERVAL_SECONDS
    fact_groups: list[str] = field(default_factory=lambda: list(DEFAULT_FACT_GROUPS))
    selected_fields: list[str] = field(default_factory=list)
    ignored_groups: list[str] = field(default_factory=lambda: list(DEFAULT_IGNORED_GROUPS))


def default_settings_path() -> Path:
    config_dir = os.environ.get(CONFIG_DIR_ENV)
    if config_dir:
        return Path(config_dir) / "settings.json"

    xdg_config_home = os.environ.get("XDG_CONFIG_HOME")
    if xdg_config_home:
        return Path(xdg_config_home) / "ansible-powered" / "settings.json"

    return Path.home() / ".config" / "ansible-powered" / "settings.json"


def load_view_settings(path: Path | None = None) -> ViewSettings:
    settings_path = path or default_settings_path()
    try:
        raw = json.loads(settings_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ViewSettings()
    except (OSError, json.JSONDecodeError):
        return ViewSettings()

    if not isinstance(raw, dict):
        return ViewSettings()

    return _settings_from_mapping(raw)


def save_view_settings(settings: ViewSettings, path: Path | None = None) -> None:
    settings_path = path or default_settings_path()
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    settings_path.write_text(
        json.dumps(asdict(settings), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _settings_from_mapping(raw: dict[str, Any]) -> ViewSettings:
    defaults = ViewSettings()
    raw_version = _int(raw.get("settings_version"), 1, minimum=1)
    ignored_groups = raw.get("ignored_groups", defaults.ignored_groups)
    if not isinstance(ignored_groups, list) or not all(isinstance(item, str) for item in ignored_groups):
        ignored_groups = defaults.ignored_groups
    selected_fields = raw.get("selected_fields", defaults.selected_fields)
    if not isinstance(selected_fields, list) or not all(isinstance(item, str) for item in selected_fields):
        selected_fields = defaults.selected_fields
    fact_groups = raw.get("fact_groups", defaults.fact_groups)
    if not isinstance(fact_groups, list) or not all(isinstance(item, str) for item in fact_groups):
        fact_groups = defaults.fact_groups
    elif raw_version < SETTINGS_VERSION:
        fact_groups = _merge_missing_defaults(fact_groups, defaults.fact_groups)
        if raw_version < 3:
            fact_groups = [group for group in fact_groups if group != "storage"]
    fact_collection_timeout_seconds = _float(
        raw.get("fact_collection_timeout_seconds"),
        defaults.fact_collection_timeout_seconds,
        minimum=0.0,
    )
    if raw_version < 7:
        fact_collection_timeout_seconds = defaults.fact_collection_timeout_seconds
    fact_collection_concurrency = _int(
        raw.get("fact_collection_concurrency"),
        defaults.fact_collection_concurrency,
        minimum=1,
    )
    if raw_version < 7 and fact_collection_concurrency == 2:
        fact_collection_concurrency = defaults.fact_collection_concurrency

    return ViewSettings(
        settings_version=SETTINGS_VERSION,
        group_enabled=_bool(raw.get("group_enabled"), defaults.group_enabled),
        group_field=_str(raw.get("group_field"), defaults.group_field),
        sort_field=_str(raw.get("sort_field"), defaults.sort_field),
        sort_reverse=_bool(raw.get("sort_reverse"), defaults.sort_reverse),
        hide_ignored_groups=_bool(raw.get("hide_ignored_groups"), defaults.hide_ignored_groups),
        status_enabled=_bool(raw.get("status_enabled"), defaults.status_enabled),
        network_traffic_enabled=_bool(
            raw.get("network_traffic_enabled"),
            defaults.network_traffic_enabled,
        ),
        status_progress_enabled=_bool(
            raw.get("status_progress_enabled"),
            defaults.status_progress_enabled,
        ),
        status_timeout_seconds=_float(
            raw.get("status_timeout_seconds"),
            defaults.status_timeout_seconds,
            minimum=0.1,
        ),
        slow_host_threshold_seconds=_float(
            raw.get("slow_host_threshold_seconds"),
            defaults.slow_host_threshold_seconds,
            minimum=0.0,
        ),
        status_refresh_interval_seconds=_float(
            raw.get("status_refresh_interval_seconds"),
            defaults.status_refresh_interval_seconds,
            minimum=1.0,
        ),
        host_poll_concurrency=_int(
            raw.get("host_poll_concurrency", raw.get("status_concurrency")),
            defaults.host_poll_concurrency,
            minimum=1,
        ),
        fact_cache_ttl_seconds=_float(
            raw.get("fact_cache_ttl_seconds"),
            defaults.fact_cache_ttl_seconds,
            minimum=0.0,
        ),
        fact_collection_timeout_seconds=fact_collection_timeout_seconds,
        fact_collection_concurrency=fact_collection_concurrency,
        ssh_connect_timeout_seconds=_float(
            raw.get("ssh_connect_timeout_seconds"),
            defaults.ssh_connect_timeout_seconds,
            minimum=0.1,
        ),
        raw_value_limit=_int(
            raw.get("raw_value_limit"),
            defaults.raw_value_limit,
            minimum=80,
        ),
        host_details_debounce_seconds=_float(
            raw.get("host_details_debounce_seconds"),
            defaults.host_details_debounce_seconds,
            minimum=0.0,
        ),
        network_traffic_refresh_interval_seconds=_float(
            raw.get("network_traffic_refresh_interval_seconds"),
            defaults.network_traffic_refresh_interval_seconds,
            minimum=0.2,
        ),
        fact_groups=fact_groups,
        selected_fields=selected_fields,
        ignored_groups=ignored_groups,
    )


def _bool(value: Any, default: bool) -> bool:
    return value if isinstance(value, bool) else default


def _str(value: Any, default: str) -> str:
    return value if isinstance(value, str) and value else default


def _float(value: Any, default: float, minimum: float) -> float:
    if isinstance(value, int | float):
        parsed = float(value)
    elif isinstance(value, str):
        try:
            parsed = float(value)
        except ValueError:
            return default
    else:
        return default

    return parsed if parsed >= minimum else default


def _int(value: Any, default: int, minimum: int) -> int:
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, float):
        parsed = int(value)
    elif isinstance(value, str):
        try:
            parsed = int(value)
        except ValueError:
            return default
    else:
        return default

    return parsed if parsed >= minimum else default


def _merge_missing_defaults(values: list[str], defaults: list[str]) -> list[str]:
    merged = list(values)
    for value in defaults:
        if value not in merged:
            merged.append(value)
    return merged
