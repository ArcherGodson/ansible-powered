"""Textual user interface."""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from pprint import pformat

from rich.style import Style
from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Footer, Header, Input, Select, SelectionList, Static
from textual.widgets.selection_list import Selection

from .actions import (
    StartedAction,
    collect_action_snapshot,
    parse_process_tree_sample,
    start_package_upgrade_action,
)
from .facts import FactCache, HostFacts
from .models import CanonicalHost, CanonicalInventory
from .settings import AVAILABLE_FACT_GROUPS, ViewSettings, load_view_settings, save_view_settings
from .status import HostStatus, STATUS_DOT, STATUS_STYLE, check_host_status
from .traffic import NetworkTrafficMonitor, format_network_rates
from .view import (
    FIELD_LABELS,
    FIELD_ORDER,
    build_host_rows,
    hidden_common_fields,
    host_field_value,
    visible_fields,
)


STATUS_COLUMN = "status"
HORIZONTAL_SCROLL_STEP = 8
REACHABLE_STATUSES = {HostStatus.ONLINE, HostStatus.SLOW}
STATUS_PROGRESS_DOTS = ("○", "◔", "◑", "◕", "●")
DEFAULT_COLUMN_MAX_WIDTH = 24
COLUMN_MAX_WIDTHS = {
    "host": 36,
    "address": 24,
    "groups": 32,
    "capabilities": 28,
    "fact:os_pretty_name": 32,
    "fact:private_ipv4": 34,
    "fact:docker_ipv4": 34,
    "fact:external_ipv4": 18,
    "fact:stack_summary": 44,
    "fact:largest_dir": 44,
}
COLUMN_MIN_WIDTHS = {
    "fact:os_pretty_name": 18,
    "fact:reboot_required": 2,
    "fact:nginx_present": 6,
    "fact:nginx_enabled": 13,
}


@dataclass(frozen=True, slots=True)
class ActionRunRecord:
    action_run_id: str
    action_id: str
    host: CanonicalHost
    root_pid: int
    dry_run: bool
    started_at: float


class InfrastructureTable(DataTable[object]):
    def on_key(self, event) -> None:
        if event.key == "left":
            self.scroll_x = _horizontal_scroll_position(self.scroll_x, -HORIZONTAL_SCROLL_STEP)
            event.prevent_default()
            event.stop()
        elif event.key == "right":
            self.scroll_x = _horizontal_scroll_position(self.scroll_x, HORIZONTAL_SCROLL_STEP)
            event.prevent_default()
            event.stop()
        elif event.key == "enter":
            action = getattr(self.app, "action_refresh_selected_host", None)
            if action is not None:
                action()
            event.prevent_default()
            event.stop()

    def on_click(self, event: events.Click) -> None:
        if event.button != 3:
            return
        row_index = event.style.meta.get("row")
        if row_index is None or row_index < 0:
            return
        try:
            row_key = self._row_locations.get_key(row_index)
        except Exception:
            return
        action = getattr(self.app, "open_actions_for_row_key", None)
        if action is not None:
            action(str(row_key.value))
            event.prevent_default()
            event.stop()


class FieldsModal(ModalScreen[list[str] | None]):
    CSS = """
    FieldsModal {
        align: center middle;
    }

    FieldsModal > Vertical {
        width: 72;
        height: 34;
        border: thick $accent;
        background: $surface;
        padding: 1 2;
    }

    FieldsModal SelectionList {
        height: 1fr;
        margin: 1 0;
    }

    .modal-title {
        text-style: bold;
    }

    .modal-actions {
        height: auto;
        align-horizontal: right;
    }

    Button {
        border: none;
        min-width: 10;
    }

    Button:focus {
        text-style: bold;
        border: none;
    }
    """

    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, selected_fields: list[str], fallback_fields: list[str]) -> None:
        super().__init__()
        self.selected_fields = selected_fields
        self.fallback_fields = fallback_fields

    def compose(self) -> ComposeResult:
        selected = set(self.selected_fields or self.fallback_fields)
        yield Vertical(
            Static("Visible table fields", classes="modal-title"),
            Static("Space toggles a field. Apply saves a manual column set."),
            SelectionList[str](
                *(
                    Selection(FIELD_LABELS[field], field, field in selected)
                    for field in FIELD_ORDER
                ),
                id="fields",
            ),
            Horizontal(
                Button("Apply", variant="primary", id="apply"),
                Button("Auto", id="auto"),
                Button("Cancel", id="cancel"),
                classes="modal-actions",
            ),
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.prevent_default()
        event.stop()
        match event.button.id:
            case "apply":
                fields = self.query_one("#fields", SelectionList).selected
                self.dismiss(list(fields))
            case "auto":
                self.dismiss([])
            case "cancel":
                self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class FieldSelectModal(ModalScreen[str | None]):
    CSS = """
    FieldSelectModal {
        align: center middle;
    }

    FieldSelectModal > Vertical {
        width: 72;
        height: auto;
        border: thick $accent;
        background: $surface;
        padding: 1 2;
    }

    FieldSelectModal Select {
        margin: 1 0;
    }

    .modal-title {
        text-style: bold;
    }

    .modal-actions {
        height: auto;
        align-horizontal: right;
    }

    Button {
        border: none;
        min-width: 10;
    }

    Button:focus {
        text-style: bold;
        border: none;
    }
    """

    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, title: str, current_field: str) -> None:
        super().__init__()
        self.modal_title = title
        self.current_field = current_field

    def compose(self) -> ComposeResult:
        yield Vertical(
            Static(self.modal_title, classes="modal-title"),
            Select[str](
                [(FIELD_LABELS[field], field) for field in FIELD_ORDER],
                value=self.current_field if self.current_field in FIELD_ORDER else "host",
                allow_blank=False,
                id="field",
            ),
            Horizontal(
                Button("Apply", variant="primary", id="apply"),
                Button("Cancel", id="cancel"),
                classes="modal-actions",
            ),
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.prevent_default()
        event.stop()
        match event.button.id:
            case "apply":
                value = self.query_one("#field", Select).value
                self.dismiss(value if isinstance(value, str) else None)
            case "cancel":
                self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class SettingsModal(ModalScreen[ViewSettings | None]):
    CSS = """
    SettingsModal {
        align: center middle;
    }

    SettingsModal > Vertical {
        width: 78;
        height: 85%;
        max-height: 42;
        border: thick $accent;
        background: $surface;
        padding: 1 2;
    }

    #settings_body {
        height: 1fr;
        margin: 1 0;
    }

    SettingsModal SelectionList {
        height: auto;
        margin: 1 0;
    }

    SettingsModal Select,
    SettingsModal Input {
        margin: 0 0 1 0;
    }

    .modal-title {
        text-style: bold;
    }

    .settings-hint {
        color: $text-muted;
    }

    .modal-actions {
        height: auto;
        align-horizontal: right;
    }

    Button {
        border: none;
        min-width: 10;
    }

    Button:focus {
        text-style: bold;
        border: none;
    }
    """

    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, settings: ViewSettings) -> None:
        super().__init__()
        self.settings = settings

    def compose(self) -> ComposeResult:
        enabled = _enabled_setting_keys(self.settings)
        yield Vertical(
            Static("Settings", classes="modal-title"),
            Static("Use space to toggle boolean settings. Numeric values are seconds.", classes="settings-hint"),
            VerticalScroll(
                SelectionList[str](
                    Selection("Group hosts", "group_enabled", "group_enabled" in enabled),
                    Selection("Reverse sort", "sort_reverse", "sort_reverse" in enabled),
                    Selection("Hide ignored groups", "hide_ignored_groups", "hide_ignored_groups" in enabled),
                    Selection("Collect status", "status_enabled", "status_enabled" in enabled),
                    Selection(
                        "Show status progress",
                        "status_progress_enabled",
                        "status_progress_enabled" in enabled,
                    ),
                    Selection(
                        "Show network traffic",
                        "network_traffic_enabled",
                        "network_traffic_enabled" in enabled,
                    ),
                    id="booleans",
                ),
                Static("Fact groups"),
                SelectionList[str](
                    *(
                        Selection(group, group, group in self.settings.fact_groups)
                        for group in AVAILABLE_FACT_GROUPS
                    ),
                    id="fact_groups",
                ),
                Static("Group field"),
                Select[str](
                    [(FIELD_LABELS[field], field) for field in FIELD_ORDER],
                    value=self.settings.group_field if self.settings.group_field in FIELD_ORDER else "groups",
                    allow_blank=False,
                    id="group_field",
                ),
                Static("Sort field"),
                Select[str](
                    [(FIELD_LABELS[field], field) for field in FIELD_ORDER],
                    value=self.settings.sort_field if self.settings.sort_field in FIELD_ORDER else "host",
                    allow_blank=False,
                    id="sort_field",
                ),
                Static("Status timeout"),
                Input(str(self.settings.status_timeout_seconds), id="status_timeout"),
                Static("Slow host threshold"),
                Input(str(self.settings.slow_host_threshold_seconds), id="slow_threshold"),
                Static("Status refresh interval"),
                Input(str(self.settings.status_refresh_interval_seconds), id="status_refresh_interval"),
                Static("Host poll concurrency"),
                Input(str(self.settings.host_poll_concurrency), id="host_poll_concurrency"),
                Static("Fact cache TTL"),
                Input(str(self.settings.fact_cache_ttl_seconds), id="fact_cache_ttl"),
                Static("Fact collection timeout"),
                Input(str(self.settings.fact_collection_timeout_seconds), id="fact_collection_timeout"),
                Static("Fact collection concurrency"),
                Input(str(self.settings.fact_collection_concurrency), id="fact_collection_concurrency"),
                Static("SSH connect timeout"),
                Input(str(self.settings.ssh_connect_timeout_seconds), id="ssh_connect_timeout"),
                Static("Raw value display limit"),
                Input(str(self.settings.raw_value_limit), id="raw_value_limit"),
                Static("Host details debounce"),
                Input(str(self.settings.host_details_debounce_seconds), id="host_details_debounce"),
                Static("Network traffic refresh interval"),
                Input(str(self.settings.network_traffic_refresh_interval_seconds), id="network_traffic_refresh_interval"),
                id="settings_body",
            ),
            Static(
                f"Visible fields: {'manual' if self.settings.selected_fields else 'auto'}",
                classes="settings-hint",
            ),
            Horizontal(
                Button("Apply", variant="primary", id="apply"),
                Button("Cancel", id="cancel"),
                classes="modal-actions",
            ),
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.prevent_default()
        event.stop()
        match event.button.id:
            case "apply":
                self.dismiss(self._settings_from_form())
            case "cancel":
                self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)

    def _settings_from_form(self) -> ViewSettings:
        enabled = set(self.query_one("#booleans", SelectionList).selected)
        group_field = self.query_one("#group_field", Select).value
        sort_field = self.query_one("#sort_field", Select).value
        fact_groups = self.query_one("#fact_groups", SelectionList).selected
        return ViewSettings(
            group_enabled="group_enabled" in enabled,
            group_field=group_field if isinstance(group_field, str) else self.settings.group_field,
            sort_field=sort_field if isinstance(sort_field, str) else self.settings.sort_field,
            sort_reverse="sort_reverse" in enabled,
            hide_ignored_groups="hide_ignored_groups" in enabled,
            status_enabled="status_enabled" in enabled,
            status_progress_enabled="status_progress_enabled" in enabled,
            network_traffic_enabled="network_traffic_enabled" in enabled,
            status_timeout_seconds=_parse_seconds(
                self.query_one("#status_timeout", Input).value,
                self.settings.status_timeout_seconds,
                minimum=0.1,
            ),
            slow_host_threshold_seconds=_parse_seconds(
                self.query_one("#slow_threshold", Input).value,
                self.settings.slow_host_threshold_seconds,
                minimum=0.0,
            ),
            status_refresh_interval_seconds=_parse_seconds(
                self.query_one("#status_refresh_interval", Input).value,
                self.settings.status_refresh_interval_seconds,
                minimum=1.0,
            ),
            host_poll_concurrency=_parse_int(
                self.query_one("#host_poll_concurrency", Input).value,
                self.settings.host_poll_concurrency,
                minimum=1,
            ),
            fact_cache_ttl_seconds=_parse_seconds(
                self.query_one("#fact_cache_ttl", Input).value,
                self.settings.fact_cache_ttl_seconds,
                minimum=0.0,
            ),
            fact_collection_timeout_seconds=_parse_seconds(
                self.query_one("#fact_collection_timeout", Input).value,
                self.settings.fact_collection_timeout_seconds,
                minimum=0.0,
            ),
            fact_collection_concurrency=_parse_int(
                self.query_one("#fact_collection_concurrency", Input).value,
                self.settings.fact_collection_concurrency,
                minimum=1,
            ),
            ssh_connect_timeout_seconds=_parse_seconds(
                self.query_one("#ssh_connect_timeout", Input).value,
                self.settings.ssh_connect_timeout_seconds,
                minimum=0.1,
            ),
            raw_value_limit=_parse_int(
                self.query_one("#raw_value_limit", Input).value,
                self.settings.raw_value_limit,
                minimum=80,
            ),
            host_details_debounce_seconds=_parse_seconds(
                self.query_one("#host_details_debounce", Input).value,
                self.settings.host_details_debounce_seconds,
                minimum=0.0,
            ),
            network_traffic_refresh_interval_seconds=_parse_seconds(
                self.query_one("#network_traffic_refresh_interval", Input).value,
                self.settings.network_traffic_refresh_interval_seconds,
                minimum=0.2,
            ),
            fact_groups=list(fact_groups),
            selected_fields=list(self.settings.selected_fields),
            ignored_groups=list(self.settings.ignored_groups),
        )


class ActionConfirmModal(ModalScreen[bool | None]):
    CSS = """
    ActionConfirmModal {
        align: center middle;
    }

    ActionConfirmModal > Vertical {
        width: 76;
        height: auto;
        border: thick $accent;
        background: $surface;
        padding: 1 2;
    }

    .modal-title {
        text-style: bold;
    }

    .settings-hint {
        color: $text-muted;
    }

    .modal-actions {
        height: auto;
        align-horizontal: right;
    }

    Button {
        border: none;
        min-width: 12;
    }

    Button:focus {
        text-style: bold;
        border: none;
    }
    """

    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, host: CanonicalHost) -> None:
        super().__init__()
        self.host = host

    def compose(self) -> ComposeResult:
        yield Vertical(
            Static("Run action", classes="modal-title"),
            Static(f"Host: {self.host.name}"),
            Static("Action: packages.upgrade"),
            Static("Risk: high. Uses sudo -n and keeps local package config files.", classes="settings-hint"),
            SelectionList[str](
                Selection("Dry run only", "dry_run", True),
                id="action_options",
            ),
            Horizontal(
                Button("Start", variant="primary", id="start"),
                Button("Cancel", id="cancel"),
                classes="modal-actions",
            ),
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.prevent_default()
        event.stop()
        match event.button.id:
            case "start":
                selected = set(self.query_one("#action_options", SelectionList).selected)
                self.dismiss("dry_run" in selected)
            case "cancel":
                self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class ActionsListModal(ModalScreen[tuple[str, str | None] | None]):
    CSS = """
    ActionsListModal {
        align: center middle;
    }

    ActionsListModal > Vertical {
        width: 92;
        height: auto;
        max-height: 32;
        border: thick $accent;
        background: $surface;
        padding: 1 2;
    }

    ActionsListModal Select {
        margin: 1 0;
    }

    .modal-title {
        text-style: bold;
    }

    .settings-hint {
        color: $text-muted;
    }

    .modal-actions {
        height: auto;
        align-horizontal: right;
    }

    Button {
        border: none;
        min-width: 10;
    }

    Button:focus {
        text-style: bold;
        border: none;
    }
    """

    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, host: CanonicalHost, action_runs: list[ActionRunRecord]) -> None:
        super().__init__()
        self.host = host
        self.action_runs = action_runs

    def compose(self) -> ComposeResult:
        options = [
            (_format_action_run_option(run), run.action_run_id)
            for run in sorted(self.action_runs, key=lambda item: item.started_at, reverse=True)
        ]
        yield Vertical(
            Static("Actions", classes="modal-title"),
            Static(f"Selected host: {self.host.name}", classes="settings-hint"),
            Select[str](
                options or [("No action runs in this session", "")],
                value=options[0][1] if options else "",
                allow_blank=False,
                id="action_run",
            ),
            Horizontal(
                Button("Connect", variant="primary", id="connect"),
                Button("New", id="new"),
                Button("Cancel", id="cancel"),
                classes="modal-actions",
            ),
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.prevent_default()
        event.stop()
        match event.button.id:
            case "connect":
                value = self.query_one("#action_run", Select).value
                self.dismiss(("connect", value) if isinstance(value, str) and value else None)
            case "new":
                self.dismiss(("new", None))
            case "cancel":
                self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class ActionMonitorModal(ModalScreen[None]):
    CSS = """
    ActionMonitorModal {
        align: center middle;
    }

    ActionMonitorModal > Vertical {
        width: 100;
        height: 80%;
        max-height: 42;
        border: thick $accent;
        background: $surface;
        padding: 1 2;
    }

    #action_body {
        height: 1fr;
        margin: 1 0;
    }

    .modal-title {
        text-style: bold;
    }

    .modal-actions {
        height: auto;
        align-horizontal: right;
    }

    Button {
        border: none;
        min-width: 10;
    }

    Button:focus {
        text-style: bold;
        border: none;
    }
    """

    BINDINGS = [("escape", "close", "Close")]

    def __init__(
        self,
        host: CanonicalHost,
        *,
        dry_run: bool,
        connect_timeout: float,
        action_run_id: str = "",
        root_pid: int | None = None,
        on_started=None,
    ) -> None:
        super().__init__()
        self.host = host
        self.dry_run = dry_run
        self.connect_timeout = connect_timeout
        self.action_run_id = action_run_id
        self.root_pid = root_pid
        self.on_started = on_started
        self.start_task: asyncio.Task[None] | None = None
        self.refresh_timer = None
        self.output: Static | None = None

    def compose(self) -> ComposeResult:
        yield Vertical(
            Static("Action monitor", classes="modal-title"),
            VerticalScroll(Static("", id="action_output"), id="action_body"),
            Horizontal(
                Button("Actions", id="actions"),
                Button("New", id="new"),
                Button("Close", id="close"),
                classes="modal-actions",
            ),
        )

    def on_mount(self) -> None:
        self.output = self.query_one("#action_output", Static)
        if self.root_pid is not None and self.action_run_id:
            self._set_output(
                f"Connecting to packages.upgrade\nHost: {self.host.name}\nRun: {self.action_run_id}\nPID: {self.root_pid}"
            )
            self.start_task = asyncio.create_task(self._monitor_existing())
        else:
            self._set_output("Starting packages.upgrade...")
            self.start_task = asyncio.create_task(self._start())

    def on_unmount(self) -> None:
        if self.start_task is not None:
            self.start_task.cancel()
        if self.refresh_timer is not None:
            self.refresh_timer.stop()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.prevent_default()
        event.stop()
        match event.button.id:
            case "actions":
                app = self.app
                host = self.host
                self.dismiss(None)
                action = getattr(app, "open_actions_for_host", None)
                if action is not None:
                    app.call_after_refresh(lambda: action(host))
            case "new":
                app = self.app
                host = self.host
                self.dismiss(None)
                action = getattr(app, "open_new_action_for_host", None)
                if action is not None:
                    app.call_after_refresh(lambda: action(host))
            case "close":
                self.dismiss(None)

    def action_close(self) -> None:
        self.dismiss(None)

    async def _start(self) -> None:
        try:
            started = await start_package_upgrade_action(
                self.host,
                dry_run=self.dry_run,
                connect_timeout=self.connect_timeout,
            )
        except Exception as exc:
            self._set_output(f"Failed to start action:\n{exc}")
            return

        self.action_run_id = started.action_run_id
        self.root_pid = started.root_pid
        if self.on_started is not None:
            self.on_started(started)
        self._set_output(
            f"Started packages.upgrade\nHost: {self.host.name}\nRun: {self.action_run_id}\nPID: {self.root_pid}"
        )
        await self._refresh()
        self.refresh_timer = self.set_interval(1.5, lambda: asyncio.create_task(self._refresh()))

    async def _monitor_existing(self) -> None:
        await self._refresh()
        self.refresh_timer = self.set_interval(1.5, lambda: asyncio.create_task(self._refresh()))

    async def _refresh(self) -> None:
        if self.root_pid is None:
            return
        result = await collect_action_snapshot(
            self.host,
            self.action_run_id,
            self.root_pid,
            connect_timeout=self.connect_timeout,
        )
        if result.returncode != 0:
            self._set_output(
                f"Action snapshot failed for {self.action_run_id}\n\n{result.stderr or result.stdout}"
            )
            return
        self._set_output(_format_action_snapshot(result.stdout, self.root_pid, self.action_run_id, self.host.name))

    def _set_output(self, content: str) -> None:
        if self.output is not None:
            self.output.update(Text(content))


class HostDetails(Static):
    def show_host(
        self,
        host: CanonicalHost | None,
        environment_settings: dict[str, str] | None = None,
        facts: HostFacts | None = None,
        facts_loading: bool = False,
        next_fact_refresh: str = "",
        raw_value_limit: int = 600,
        fact_groups: list[str] | None = None,
    ) -> None:
        if host is None:
            self.update(Text(_format_environment_settings(environment_settings) or "No host selected"))
            return

        raw_lines = _format_raw_vars(host.raw_vars, raw_value_limit)
        environment_lines = _format_environment_settings(environment_settings)
        fact_lines = _format_facts(facts, facts_loading)
        content = "\n".join(
            [
                host.name,
                "",
                f"Address: {host.connection.hostname}:{host.connection.port}",
                f"User: {host.connection.user or ''}",
                f"Kind: {host.display_kind}",
                f"Environment: {host.display_environment}",
                f"Location: {host.display_location}",
                f"Groups: {', '.join(host.groups)}",
                f"Capabilities: {', '.join(host.capabilities)}",
                "",
                "Environment settings",
                environment_lines or "  <none hidden>",
                "",
                "Collected facts",
                f"Enabled groups: {', '.join(fact_groups or []) or '<none>'}",
                f"Next refresh: {next_fact_refresh or '<not scheduled>'}",
                fact_lines,
                "",
                "Interpretation",
                f"Kind source: {host.kind.provenance.source}",
                f"Kind confidence: {host.kind.provenance.confidence}",
                "",
                "Raw hostvars",
                raw_lines or "  <empty>",
            ]
        )
        self.update(Text(content))


class InfrastructureApp(App[None]):
    CSS = """
    DataTable {
        width: 2fr;
    }

    HostDetails {
        width: 1fr;
        padding: 1 2;
        border-left: solid $accent;
    }
    """

    BINDINGS = [
        ("g", "toggle_grouping", "Group"),
        ("f", "choose_group_field", "Group field"),
        ("s", "choose_sort_field", "Sort field"),
        ("r", "toggle_sort_reverse", "Reverse"),
        ("v", "choose_visible_fields", "Visible fields"),
        ("a", "open_actions", "Actions"),
        ("enter", "refresh_selected_host", "Refresh facts"),
        ("o", "toggle_status", "Status"),
        ("p", "open_settings", "Settings"),
        ("q", "quit", "Quit"),
    ]

    def __init__(self, inventory: CanonicalInventory) -> None:
        super().__init__()
        self.inventory = inventory
        self.hosts = inventory.hosts
        self.settings = load_view_settings()
        self.statuses: dict[str, HostStatus] = {}
        self.table: DataTable[object] | None = None
        self.details: HostDetails | None = None
        self.row_hosts: dict[str, CanonicalHost] = {}
        self.host_row_keys: dict[str, set[str]] = {}
        self.visible_fields: list[str] = []
        self.environment_settings: dict[str, str] = {}
        self.status_loop_task: asyncio.Task[None] | None = None
        self.next_status_check_at: float | None = None
        self.status_progress_timer = None
        self.network_traffic_timer = None
        self.network_traffic_monitor = NetworkTrafficMonitor()
        self.network_traffic_label = ""
        self.fact_cache = FactCache(ttl_seconds=self.settings.fact_cache_ttl_seconds)
        self.fact_queue: asyncio.Queue[CanonicalHost] = asyncio.Queue()
        self.fact_workers: list[asyncio.Task[None]] = []
        self.fact_jobs: set[str] = set()
        self.forced_fact_jobs: set[str] = set()
        self.selected_details_task: asyncio.Task[None] | None = None
        self.selected_host: CanonicalHost | None = None
        self.table_rebuilding = False
        self.action_runs: dict[str, ActionRunRecord] = {}
        self.pending_fact_rebuild_task: asyncio.Task[None] | None = None

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal():
            self.table = InfrastructureTable()
            self.table.cursor_type = "row"
            yield self.table
            self.details = HostDetails()
            yield self.details
        yield Footer()

    def on_mount(self) -> None:
        if self.table is None:
            return

        self._rebuild_table()

        if self.hosts and self.details is not None:
            self._select_host(self.hosts[0])

        if self.settings.status_enabled:
            self._start_status_collection()

        self._sync_status_progress_timer()
        self._sync_network_traffic_timer()
        self._refresh_subtitle()
        self._focus_table()

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if self.details is None or self.table_rebuilding:
            return
        host = self.row_hosts.get(str(event.row_key.value))
        if host is None:
            return
        self._select_host(host, defer=True)

    def on_unmount(self) -> None:
        self._cancel_status_collection()
        self._cancel_status_progress_timer()
        self._cancel_network_traffic_timer()
        self._cancel_fact_tasks()
        self._cancel_selected_details_update()
        self._cancel_pending_fact_rebuild()

    def action_toggle_grouping(self) -> None:
        self.settings.group_enabled = not self.settings.group_enabled
        self.notify(f"Grouping {'enabled' if self.settings.group_enabled else 'disabled'}")
        self._persist_and_rebuild()

    def action_choose_group_field(self) -> None:
        self.push_screen(
            FieldSelectModal("Group by field", self.settings.group_field),
            callback=self._apply_group_field,
        )

    def action_choose_sort_field(self) -> None:
        self.push_screen(
            FieldSelectModal("Sort by field", self.settings.sort_field),
            callback=self._apply_sort_field,
        )

    def action_toggle_sort_reverse(self) -> None:
        self.settings.sort_reverse = not self.settings.sort_reverse
        self.notify(f"Sort direction: {'descending' if self.settings.sort_reverse else 'ascending'}")
        self._persist_and_rebuild()

    def action_choose_visible_fields(self) -> None:
        self.push_screen(
            FieldsModal(self.settings.selected_fields, self.visible_fields),
            callback=self._apply_visible_fields,
        )

    def action_toggle_status(self) -> None:
        self.settings.status_enabled = not self.settings.status_enabled
        self._save_settings()

        if self.settings.status_enabled:
            self._start_status_collection()
        else:
            self._cancel_status_collection()
            self.statuses.clear()
            self._rebuild_table()
        self.notify(f"Status collection {'enabled' if self.settings.status_enabled else 'disabled'}")
        self._sync_status_progress_timer()
        self._refresh_subtitle()

    def action_open_settings(self) -> None:
        self.push_screen(SettingsModal(self.settings), callback=self._apply_settings)

    def action_open_actions(self) -> None:
        latest = self._latest_action_run()
        if latest is not None:
            self._connect_action_run(latest.action_run_id)
            return
        if self.selected_host is None:
            self.notify("No host selected", severity="warning")
            return
        self.open_actions_for_host(self.selected_host)

    def open_actions_for_row_key(self, row_key: str) -> None:
        host = self.row_hosts.get(row_key)
        if host is None:
            return
        self._select_host(host)
        self.open_actions_for_host(host)

    def open_actions_for_host(self, host: CanonicalHost) -> None:
        self.push_screen(
            ActionsListModal(host, list(self.action_runs.values())),
            callback=lambda result: self._handle_actions_choice(host, result),
        )

    def open_new_action_for_host(self, host: CanonicalHost) -> None:
        self.push_screen(ActionConfirmModal(host), callback=lambda dry_run: self._start_action(host, dry_run))

    def _handle_actions_choice(
        self,
        host: CanonicalHost,
        result: tuple[str, str | None] | None,
    ) -> None:
        if result is None:
            return
        action, action_run_id = result
        if action == "new":
            self.open_new_action_for_host(host)
            return
        if action == "connect" and action_run_id:
            self._connect_action_run(action_run_id)

    def _start_action(self, host: CanonicalHost, dry_run: bool | None) -> None:
        if dry_run is None:
            return
        self.push_screen(
            ActionMonitorModal(
                host,
                dry_run=dry_run,
                connect_timeout=self.settings.ssh_connect_timeout_seconds,
                on_started=lambda started: self._register_action_run(host, dry_run, started),
            )
        )

    def _latest_action_run(self) -> ActionRunRecord | None:
        if not self.action_runs:
            return None
        return max(self.action_runs.values(), key=lambda run: run.started_at)

    def _register_action_run(self, host: CanonicalHost, dry_run: bool, started: StartedAction) -> None:
        self.action_runs[started.action_run_id] = ActionRunRecord(
            action_run_id=started.action_run_id,
            action_id="packages.upgrade",
            host=host,
            root_pid=started.root_pid,
            dry_run=dry_run,
            started_at=time.monotonic(),
        )

    def _connect_action_run(self, action_run_id: str) -> None:
        record = self.action_runs.get(action_run_id)
        if record is None:
            self.notify("Action run is not known in this session", severity="warning")
            return
        self.push_screen(
            ActionMonitorModal(
                record.host,
                dry_run=record.dry_run,
                connect_timeout=self.settings.ssh_connect_timeout_seconds,
                action_run_id=record.action_run_id,
                root_pid=record.root_pid,
            )
        )

    def action_refresh_selected_host(self) -> None:
        if self.selected_host is None:
            return
        self._select_host(self.selected_host, force=True)

    def _persist_and_rebuild(self) -> None:
        self._save_settings()
        self._rebuild_table()
        self._refresh_subtitle()

    def _apply_group_field(self, field: str | None) -> None:
        if field is None:
            return
        self.settings.group_field = field
        self.settings.group_enabled = True
        self._persist_and_rebuild()

    def _apply_sort_field(self, field: str | None) -> None:
        if field is None:
            return
        self.settings.sort_field = field
        self._persist_and_rebuild()

    def _apply_visible_fields(self, fields: list[str] | None) -> None:
        if fields is None:
            return
        self.settings.selected_fields = fields
        self._persist_and_rebuild()

    def _apply_settings(self, settings: ViewSettings | None) -> None:
        if settings is None:
            return

        status_was_enabled = self.settings.status_enabled
        previous_fact_groups = list(self.settings.fact_groups)
        self.settings = settings
        self.fact_cache.ttl_seconds = settings.fact_cache_ttl_seconds
        self._sync_fact_workers()
        self._cancel_selected_details_update()
        fact_groups_changed = self.settings.fact_groups != previous_fact_groups
        if fact_groups_changed:
            self._cancel_fact_tasks()
            self.fact_cache.clear()
        if status_was_enabled and not settings.status_enabled:
            self._cancel_status_collection()
            self.statuses.clear()
        elif status_was_enabled and settings.status_enabled:
            self._cancel_status_collection()
        self._persist_and_rebuild()
        if settings.status_enabled:
            self._start_status_collection()
        self._sync_status_progress_timer()
        self._sync_network_traffic_timer()
        if self.selected_host is not None:
            self._select_host(self.selected_host)

    def _save_settings(self) -> None:
        try:
            save_view_settings(self.settings)
        except OSError as exc:
            self.notify(f"Could not save settings: {exc}", severity="warning")

    def _rebuild_table(self, *, preserve_view: bool = True) -> None:
        if self.table is None:
            return

        selected_host_name = self.selected_host.name if self.selected_host is not None else None
        previous_scroll_x = self.table.scroll_x
        previous_scroll_y = self.table.scroll_y

        self.table_rebuilding = True
        try:
            self.row_hosts.clear()
            self.host_row_keys.clear()
            self.table.clear(columns=True)
            facts_by_host = self.fact_cache.cached_by_host()
            self.visible_fields = visible_fields(self.hosts, self.settings, facts_by_host)
            self.environment_settings = hidden_common_fields(self.hosts, self.settings, facts_by_host)
            self.table.add_column("", key=STATUS_COLUMN, width=1)
            for field in self.visible_fields:
                self.table.add_column(
                    FIELD_LABELS[field],
                    key=field,
                    width=_column_width(field, self.hosts, self.settings, facts_by_host),
                )

            for row in build_host_rows(self.hosts, self.settings, facts_by_host):
                if row.is_group:
                    values = [
                        Text(f"▸ {row.values[0]}", style="bold cyan"),
                        *(Text("") for _ in self.visible_fields[1:]),
                    ]
                    self.table.add_row(
                        "",
                        *values,
                        key=row.key,
                    )
                    continue

                if row.host is None:
                    continue

                self.row_hosts[row.key] = row.host
                self.host_row_keys.setdefault(row.host.name, set()).add(row.key)
                status_text = self._status_text(row.host)
                values = [
                    host_field_value(row.host, field, self.settings, facts_by_host)
                    for field in self.visible_fields
                ]
                if self.settings.group_enabled and values:
                    values[0] = f"  {values[0]}"
                self.table.add_row(
                    status_text,
                    *values,
                    key=row.key,
                )

            if preserve_view:
                self._restore_table_view(selected_host_name, previous_scroll_x, previous_scroll_y)
        finally:
            self.table_rebuilding = False

    def _focus_table(self) -> None:
        if self.table is None:
            return
        try:
            self.table.focus()
        except Exception:
            pass

    def _status_text(self, host: CanonicalHost) -> Text:
        status = self.statuses.get(host.name, HostStatus.UNKNOWN)
        if not self.settings.status_enabled:
            status = HostStatus.UNKNOWN

        return Text(
            self._status_dot(host, status),
            style=Style.parse(STATUS_STYLE[status]),
        )

    def _status_dot(self, host: CanonicalHost, status: HostStatus) -> str:
        if not self.settings.status_progress_enabled:
            return STATUS_DOT[status]

        progress = self._status_progress(host, status)
        if progress is None:
            return STATUS_DOT[status]
        return _progress_dot(progress)

    def _status_progress(self, host: CanonicalHost, status: HostStatus) -> float | None:
        if status in REACHABLE_STATUSES:
            next_fact_refresh_at = self.fact_cache.next_refresh_at(host)
            if next_fact_refresh_at is None:
                return 0.0
            return _remaining_fraction(
                next_fact_refresh_at,
                self.settings.fact_cache_ttl_seconds,
            )

        if self.next_status_check_at is None:
            return 1.0
        return _remaining_fraction(
            self.next_status_check_at,
            self.settings.status_refresh_interval_seconds,
        )

    def _start_status_collection(self) -> None:
        if self.status_loop_task is not None and not self.status_loop_task.done():
            return
        for host in self.hosts:
            self.statuses.setdefault(host.name, HostStatus.UNKNOWN)
        self.status_loop_task = asyncio.create_task(self._status_loop())
        self.next_status_check_at = time.monotonic()
        self._rebuild_table()

    def _cancel_status_collection(self) -> None:
        if self.status_loop_task is not None:
            self.status_loop_task.cancel()
        self.status_loop_task = None
        self.next_status_check_at = None

    def _select_host(
        self,
        host: CanonicalHost | None,
        *,
        force: bool = False,
        defer: bool = False,
    ) -> None:
        self._cancel_selected_details_update()
        self.selected_host = host
        if (
            defer
            and not force
            and host is not None
            and self.settings.host_details_debounce_seconds > 0
        ):
            self.selected_details_task = asyncio.create_task(
                self._show_selected_host_after(
                    host,
                    self.settings.host_details_debounce_seconds,
                )
            )
            return

        self._show_selected_host(host, force=force)

    def _show_selected_host(self, host: CanonicalHost | None, *, force: bool = False) -> None:
        if self.details is None:
            return

        if host is None:
            self.details.show_host(
                None,
                self.environment_settings,
                fact_groups=self.settings.fact_groups,
            )
            return

        cached_facts = self.fact_cache.get_cached(host)
        if cached_facts is not None and not force:
            self.details.show_host(
                host,
                self.environment_settings,
                facts=cached_facts,
                next_fact_refresh=self._next_fact_refresh_label(host),
                raw_value_limit=self.settings.raw_value_limit,
                fact_groups=self.settings.fact_groups,
            )
            return

        stored_facts = self.fact_cache.get_stored(host)
        self.details.show_host(
            host,
            self.environment_settings,
            facts=stored_facts,
            facts_loading=host.name in self.fact_jobs and stored_facts is None,
            next_fact_refresh=self._next_fact_refresh_label(host),
            raw_value_limit=self.settings.raw_value_limit,
            fact_groups=self.settings.fact_groups,
        )
        if force:
            self._start_fact_collection(host, force=True)

    def _start_fact_collection(self, host: CanonicalHost, *, force: bool) -> None:
        if host.name in self.fact_jobs:
            if force:
                self.forced_fact_jobs.add(host.name)
            if self.selected_host is not None and self.selected_host.name == host.name:
                self._refresh_selected_host_details()
            return

        if force:
            self.forced_fact_jobs.add(host.name)
        self.fact_jobs.add(host.name)
        self.fact_queue.put_nowait(host)
        self._sync_fact_workers()
        self._update_host_status_cells(host)
        if self.selected_host is not None and self.selected_host.name == host.name:
            self._refresh_selected_host_details()

    def _sync_fact_workers(self) -> None:
        self.fact_workers = [worker for worker in self.fact_workers if not worker.done()]
        desired_count = max(1, self.settings.fact_collection_concurrency)
        while len(self.fact_workers) > desired_count:
            self.fact_workers.pop().cancel()
        while len(self.fact_workers) < desired_count:
            self.fact_workers.append(asyncio.create_task(self._fact_worker()))

    async def _fact_worker(self) -> None:
        while True:
            queue = self.fact_queue
            host = await queue.get()
            force = host.name in self.forced_fact_jobs
            if force:
                self.forced_fact_jobs.discard(host.name)
            try:
                facts = await self.fact_cache.get_or_collect(
                    host,
                    force=force,
                    timeout=self.settings.fact_collection_timeout_seconds,
                    connect_timeout=self.settings.ssh_connect_timeout_seconds,
                    fact_groups=self.settings.fact_groups,
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                facts = HostFacts(values={}, fetched_at=0, error=str(exc))
            finally:
                try:
                    queue.task_done()
                except ValueError:
                    pass
                self.fact_jobs.discard(host.name)

            self._on_facts_collected(host, facts)
            if host.name in self.forced_fact_jobs:
                self._start_fact_collection(host, force=True)

    def _on_facts_collected(self, host: CanonicalHost, facts: HostFacts) -> None:
        if self.selected_host is not None and self.selected_host.name == host.name and self.details is not None:
            self.details.show_host(
                host,
                self.environment_settings,
                facts=facts,
                next_fact_refresh=self._next_fact_refresh_label(host),
                raw_value_limit=self.settings.raw_value_limit,
                fact_groups=self.settings.fact_groups,
            )
        self._update_host_status_cells(host)
        self._refresh_fact_cells(host)

    def _cancel_fact_tasks(self) -> None:
        for worker in self.fact_workers:
            worker.cancel()
        self.fact_workers.clear()
        self.fact_jobs.clear()
        self.forced_fact_jobs.clear()
        self.fact_queue = asyncio.Queue()

    def _cancel_selected_details_update(self) -> None:
        current_task = asyncio.current_task()
        if self.selected_details_task is not None and self.selected_details_task is not current_task:
            self.selected_details_task.cancel()
        self.selected_details_task = None

    async def _show_selected_host_after(self, host: CanonicalHost, delay: float) -> None:
        await asyncio.sleep(delay)
        if self.selected_host is not None and self.selected_host.name == host.name:
            self.selected_details_task = None
            self._show_selected_host(host)

    async def _status_loop(self) -> None:
        while self.settings.status_enabled:
            await self._collect_all_statuses()
            self.next_status_check_at = time.monotonic() + self.settings.status_refresh_interval_seconds
            self._refresh_status_cells()
            await asyncio.sleep(self.settings.status_refresh_interval_seconds)

    async def _collect_all_statuses(self) -> None:
        queue: asyncio.Queue[CanonicalHost] = asyncio.Queue()
        for host in self.hosts:
            queue.put_nowait(host)

        async def worker() -> None:
            while True:
                try:
                    host = queue.get_nowait()
                except asyncio.QueueEmpty:
                    return
                try:
                    await self._collect_host_status(host)
                finally:
                    queue.task_done()

        worker_count = _worker_count(len(self.hosts), self.settings.host_poll_concurrency)
        await asyncio.gather(*(asyncio.create_task(worker()) for _ in range(worker_count)))

    async def _collect_host_status(self, host: CanonicalHost) -> None:
        previous_status = self.statuses.get(host.name, HostStatus.UNKNOWN)
        result = await check_host_status(
            host,
            timeout=self.settings.status_timeout_seconds,
            slow_threshold=self.settings.slow_host_threshold_seconds,
        )
        self.statuses[host.name] = result.status
        self._update_host_status_cells(host)
        if _became_reachable(previous_status, result.status):
            self._start_fact_collection(host, force=False)

    def _update_host_status_cells(self, host: CanonicalHost) -> None:
        if self.table is None:
            return
        for row_key in self.host_row_keys.get(host.name, set()):
            self.table.update_cell(row_key, STATUS_COLUMN, self._status_text(host))

    def _refresh_status_cells(self) -> None:
        if self.table is None:
            return
        for host in self.hosts:
            self._update_host_status_cells(host)

    def _sync_status_progress_timer(self) -> None:
        if self.status_progress_timer is None:
            self.status_progress_timer = self.set_interval(1.0, self._maintenance_tick)
        self._refresh_status_cells()

    def _maintenance_tick(self) -> None:
        if self.settings.status_progress_enabled:
            self._refresh_status_cells()
        self._refresh_selected_host_details()
        self._refresh_due_reachable_facts()

    def _refresh_selected_host_details(self) -> None:
        if self.selected_host is None or self.details is None:
            return
        if self.selected_details_task is not None and not self.selected_details_task.done():
            return
        host = self.selected_host
        facts = self.fact_cache.get_stored(host)
        self.details.show_host(
            host,
            self.environment_settings,
            facts=facts,
            facts_loading=host.name in self.fact_jobs and facts is None,
            next_fact_refresh=self._next_fact_refresh_label(host),
            raw_value_limit=self.settings.raw_value_limit,
            fact_groups=self.settings.fact_groups,
        )

    def _refresh_due_reachable_facts(self) -> None:
        if not self.settings.status_enabled:
            return
        now = time.monotonic()
        for host in self.hosts:
            if self.statuses.get(host.name, HostStatus.UNKNOWN) not in REACHABLE_STATUSES:
                continue
            if not self._facts_due(host, now):
                continue
            self._start_fact_collection(host, force=False)

    def _facts_due(self, host: CanonicalHost, now: float) -> bool:
        if host.name in self.fact_jobs:
            return False
        return self.fact_cache.get_cached(host, now=now) is None

    def _cancel_status_progress_timer(self) -> None:
        if self.status_progress_timer is not None:
            self.status_progress_timer.stop()
        self.status_progress_timer = None

    def _sync_network_traffic_timer(self) -> None:
        if not self.settings.network_traffic_enabled:
            self._cancel_network_traffic_timer()
            self.network_traffic_label = ""
            self._refresh_subtitle()
            return

        self._cancel_network_traffic_timer()
        self.network_traffic_monitor = NetworkTrafficMonitor()
        self._refresh_network_traffic()
        self.network_traffic_timer = self.set_interval(
            self.settings.network_traffic_refresh_interval_seconds,
            self._refresh_network_traffic,
        )

    def _cancel_network_traffic_timer(self) -> None:
        if self.network_traffic_timer is not None:
            self.network_traffic_timer.stop()
        self.network_traffic_timer = None

    def _refresh_network_traffic(self) -> None:
        self.network_traffic_label = format_network_rates(self.network_traffic_monitor.sample())
        self._refresh_subtitle()

    def _refresh_fact_cells(self, host: CanonicalHost) -> None:
        facts_by_host = self.fact_cache.cached_by_host()
        if (
            self.settings.group_field.startswith("fact:")
            or self.settings.sort_field.startswith("fact:")
        ):
            self._schedule_fact_rebuild()
            return

        if self.table is None:
            return
        for field in self.visible_fields:
            if not field.startswith("fact:"):
                continue
            value = host_field_value(host, field, self.settings, facts_by_host)
            self._ensure_column_width(field, value)
            for row_key in self.host_row_keys.get(host.name, set()):
                self.table.update_cell(row_key, field, value)

    def _ensure_column_width(self, field: str, value: str) -> None:
        if self.table is None:
            return

        for column_key, column in self.table.columns.items():
            if column_key.value != field:
                continue
            width = _bounded_column_width(field, max(len(FIELD_LABELS[field]), len(value)))
            if width > column.width:
                column.width = width
                self.table._require_update_dimensions = True
                self.table.refresh()
            return

    def _schedule_fact_rebuild(self) -> None:
        if self.pending_fact_rebuild_task is not None and not self.pending_fact_rebuild_task.done():
            return
        self.pending_fact_rebuild_task = asyncio.create_task(self._rebuild_table_after_fact_burst())

    async def _rebuild_table_after_fact_burst(self) -> None:
        try:
            await asyncio.sleep(0.75)
            self._rebuild_table()
        finally:
            self.pending_fact_rebuild_task = None

    def _cancel_pending_fact_rebuild(self) -> None:
        if self.pending_fact_rebuild_task is not None:
            self.pending_fact_rebuild_task.cancel()
        self.pending_fact_rebuild_task = None

    def _restore_table_view(
        self,
        selected_host_name: str | None,
        scroll_x: float,
        scroll_y: float,
    ) -> None:
        if self.table is None:
            return

        if selected_host_name:
            row_keys = self.host_row_keys.get(selected_host_name)
            if row_keys:
                row_key = sorted(row_keys)[0]
                try:
                    self.table.move_cursor(row=self.table.get_row_index(row_key), scroll=False)
                except Exception:
                    pass

        self.table.scroll_x = scroll_x
        self.table.scroll_y = scroll_y

    def _refresh_subtitle(self) -> None:
        self.sub_title = self.network_traffic_label

    def _next_fact_refresh_label(self, host: CanonicalHost) -> str:
        if host.name in self.fact_jobs:
            return "collecting now"
        next_refresh_at = self.fact_cache.next_refresh_at(host)
        if next_refresh_at is None:
            return "after first collection"
        remaining = max(0.0, next_refresh_at - time.monotonic())
        if remaining <= 0:
            return "now"
        return f"in {remaining:.0f}s"


def _format_raw_vars(raw_vars: dict[str, object], value_limit: int) -> str:
    lines: list[str] = []
    for key, value in sorted(raw_vars.items()):
        formatted = pformat(value, width=88, compact=True)
        formatted = _truncate(formatted, limit=value_limit)
        lines.append(f"  {key}: {formatted}")
    return "\n".join(lines)


def _format_environment_settings(settings: dict[str, str] | None) -> str:
    if not settings:
        return ""

    lines = []
    for field, value in settings.items():
        display_value = value or "<empty across inventory>"
        lines.append(f"  {FIELD_LABELS[field]}: {display_value}")
    return "\n".join(lines)


def _format_facts(facts: HostFacts | None, loading: bool) -> str:
    if loading:
        return "  loading..."
    if facts is None:
        return "  <not collected>"
    if facts.error:
        return f"  error: {facts.error}"
    if not facts.values:
        return "  <empty>"
    return "\n".join(f"  {key}: {value}" for key, value in sorted(facts.values.items()))


def _format_action_run_option(run: ActionRunRecord, now: float | None = None) -> str:
    current_time = time.monotonic() if now is None else now
    age = max(0.0, current_time - run.started_at)
    mode = "dry-run" if run.dry_run else "real"
    return (
        f"{run.host.name} | {run.action_id} | {mode} | "
        f"pid={run.root_pid} | {run.action_run_id} | age={age:.0f}s"
    )


def _format_action_snapshot(snapshot: str, root_pid: int, action_run_id: str, host_name: str) -> str:
    sections = _split_action_snapshot(snapshot)
    status = _loads_json(sections.get("STATUS", ""))
    result = _loads_json(sections.get("RESULT", ""))
    sample = parse_process_tree_sample(sections.get("PS", ""), root_pid)
    stdout_tail = sections.get("STDOUT", "").strip()
    stderr_tail = sections.get("STDERR", "").strip()

    state = str(status.get("state") or result.get("state") or "unknown")
    phase = str(status.get("phase") or result.get("phase") or "unknown")
    exit_code = status.get("exit_code") or result.get("exit_code") or ""
    reboot_required = result.get("reboot_required", "")
    dry_run = result.get("dry_run", "")

    lines = [
        "packages.upgrade",
        f"Host: {host_name}",
        f"Run: {action_run_id}",
        f"State: {state}",
        f"Phase: {phase}",
        f"PID: {root_pid}",
        f"Processes: {sample.process_count}",
        f"CPU: {sample.cpu_percent:.1f}%",
        f"MEM: {_format_kib(sample.rss_kib)}",
    ]
    if exit_code != "":
        lines.append(f"Exit code: {exit_code}")
    if reboot_required:
        lines.append(f"Reboot required: {reboot_required}")
    if dry_run:
        lines.append(f"Dry run: {dry_run}")
    if not status and not result:
        lines.append("Warning: status/result files are not readable yet")

    lines.extend(["", "stdout", stdout_tail or "  <empty>", "", "stderr", stderr_tail or "  <empty>"])
    return "\n".join(lines)


def _split_action_snapshot(snapshot: str) -> dict[str, str]:
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in snapshot.splitlines():
        if line.startswith("__") and line.endswith("__"):
            current = line.strip("_")
            sections.setdefault(current, [])
            continue
        if current is not None:
            sections[current].append(line)
    return {key: "\n".join(value).strip() for key, value in sections.items()}


def _loads_json(value: str) -> dict[str, object]:
    if not value.strip():
        return {}
    try:
        loaded = json.loads(value)
    except json.JSONDecodeError:
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _format_kib(value: int) -> str:
    if value < 1024:
        return f"{value} KiB"
    mib = value / 1024
    if mib < 1024:
        return f"{mib:.1f} MiB"
    return f"{mib / 1024:.1f} GiB"


def _enabled_setting_keys(settings: ViewSettings) -> set[str]:
    enabled = set()
    for key in (
        "group_enabled",
        "sort_reverse",
        "hide_ignored_groups",
        "status_enabled",
        "status_progress_enabled",
        "network_traffic_enabled",
    ):
        if getattr(settings, key):
            enabled.add(key)
    return enabled


def _parse_seconds(value: str, default: float, minimum: float) -> float:
    try:
        parsed = float(value)
    except ValueError:
        return default
    return parsed if parsed >= minimum else default


def _parse_int(value: str, default: int, minimum: int) -> int:
    try:
        parsed = int(value)
    except ValueError:
        return default
    return parsed if parsed >= minimum else default


def _truncate(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    return value[: limit - 15].rstrip() + " ... <truncated>"


def _horizontal_scroll_position(current: float, delta: int) -> float:
    return max(0.0, current + delta)


def _column_width(
    field: str,
    hosts: list[CanonicalHost],
    settings: ViewSettings,
    facts_by_host: dict[str, HostFacts],
) -> int:
    label_width = len(FIELD_LABELS[field])
    value_width = max(
        (len(host_field_value(host, field, settings, facts_by_host)) for host in hosts),
        default=0,
    )
    return _bounded_column_width(field, max(label_width, value_width))


def _bounded_column_width(field: str, desired_width: int) -> int:
    minimum = COLUMN_MIN_WIDTHS.get(field, len(FIELD_LABELS[field]))
    maximum = COLUMN_MAX_WIDTHS.get(field, DEFAULT_COLUMN_MAX_WIDTH)
    return min(max(desired_width, minimum), maximum)


def _became_reachable(previous: HostStatus, current: HostStatus) -> bool:
    return previous not in REACHABLE_STATUSES and current in REACHABLE_STATUSES


def _remaining_fraction(deadline: float, interval: float, now: float | None = None) -> float:
    if interval <= 0:
        return 0.0
    current_time = time.monotonic() if now is None else now
    return max(0.0, min(1.0, (deadline - current_time) / interval))


def _progress_dot(remaining_fraction: float) -> str:
    if remaining_fraction > 0.75:
        return STATUS_PROGRESS_DOTS[4]
    if remaining_fraction > 0.5:
        return STATUS_PROGRESS_DOTS[3]
    if remaining_fraction > 0.25:
        return STATUS_PROGRESS_DOTS[2]
    if remaining_fraction > 0:
        return STATUS_PROGRESS_DOTS[1]
    return STATUS_PROGRESS_DOTS[0]


def _worker_count(total_items: int, concurrency: int) -> int:
    if total_items <= 0:
        return 0
    return max(1, min(total_items, concurrency))
