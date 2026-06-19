"""Operational action definitions and portable monitoring helpers."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from enum import StrEnum
from shlex import quote
from uuid import uuid4

from .models import CanonicalHost
from .settings import DEFAULT_SSH_CONNECT_TIMEOUT_SECONDS


class ActionRisk(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ActionState(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ActionDefinition:
    action_id: str
    title: str
    description: str
    risk: ActionRisk
    requires_confirmation: bool
    requires_become: bool
    supports_multiple_targets: bool
    default_timeout_seconds: float | None = None


@dataclass(frozen=True, slots=True)
class ProcessTreeSample:
    root_pid: int
    process_count: int
    cpu_percent: float
    rss_kib: int
    pids: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class RemoteCommandResult:
    returncode: int
    stdout: str
    stderr: str


@dataclass(frozen=True, slots=True)
class StartedAction:
    action_run_id: str
    root_pid: int


PACKAGE_UPGRADE_ACTION = ActionDefinition(
    action_id="packages.upgrade",
    title="Upgrade packages",
    description="Run non-interactive package upgrade while keeping local config files.",
    risk=ActionRisk.HIGH,
    requires_confirmation=True,
    requires_become=True,
    supports_multiple_targets=True,
    default_timeout_seconds=None,
)


def registered_actions() -> dict[str, ActionDefinition]:
    return {PACKAGE_UPGRADE_ACTION.action_id: PACKAGE_UPGRADE_ACTION}


def build_package_upgrade_script(action_run_id: str, *, dry_run: bool = False) -> str:
    action_run_id = _safe_action_run_id(action_run_id)
    upgrade_command = (
        "apt-get -s upgrade"
        if dry_run
        else "apt-get -y "
        '-o Dpkg::Options::="--force-confdef" '
        '-o Dpkg::Options::="--force-confold" '
        "upgrade"
    )
    return "\n".join(
        [
            "#!/bin/sh",
            "set -u",
            f"ACTION_ID={quote(action_run_id)}",
            f"DRY_RUN={quote('yes' if dry_run else 'no')}",
            'ACTION_ROOT="${ANSIBLE_POWERED_ACTION_ROOT:-/var/tmp/ansible-powered/actions}"',
            'ACTION_DIR="$ACTION_ROOT/$ACTION_ID"',
            'mkdir -p "$ACTION_DIR"',
            'chmod 700 "$ACTION_DIR"',
            'printf "%s\\n" "$$" > "$ACTION_DIR/pid"',
            'write_status() {',
            '  state="$1"',
            '  phase="$2"',
            '  code="${3:-}"',
            '  printf \'{"state":"%s","phase":"%s","exit_code":"%s","pid":%s}\\n\' "$state" "$phase" "$code" "$$" > "$ACTION_DIR/status.json"',
            '}',
            'write_status running preflight',
            'exec >> "$ACTION_DIR/stdout.log" 2>> "$ACTION_DIR/stderr.log"',
            'started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"',
            'printf \'{"started_at":"%s","action":"packages.upgrade"}\\n\' "$started_at" > "$ACTION_DIR/result.json"',
            'if ! command -v apt-get >/dev/null 2>&1; then',
            '  printf "%s\\n" "apt-get is not available"',
            '  write_status failed preflight 127',
            "  exit 127",
            "fi",
            "export DEBIAN_FRONTEND=noninteractive",
            'write_status running apt_update',
            "apt-get update",
            "update_code=$?",
            'if [ "$update_code" -ne 0 ]; then',
            '  write_status failed apt_update "$update_code"',
            '  printf \'{"started_at":"%s","finished_at":"%s","action":"packages.upgrade","exit_code":%s,"phase":"apt_update"}\\n\' "$started_at" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$update_code" > "$ACTION_DIR/result.json"',
            '  exit "$update_code"',
            "fi",
            'write_status running apt_upgrade',
            upgrade_command,
            "upgrade_code=$?",
            'finished_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"',
            'reboot_required="no"',
            '[ -f /var/run/reboot-required ] && reboot_required="yes"',
            'if [ "$upgrade_code" -eq 0 ]; then state=succeeded; else state=failed; fi',
            'write_status "$state" apt_upgrade "$upgrade_code"',
            'printf \'{"started_at":"%s","finished_at":"%s","action":"packages.upgrade","exit_code":%s,"reboot_required":"%s","dry_run":"%s"}\\n\' "$started_at" "$finished_at" "$upgrade_code" "$reboot_required" "$DRY_RUN" > "$ACTION_DIR/result.json"',
            'exit "$upgrade_code"',
        ]
    )


def build_portable_start_command(action_run_id: str, script: str) -> str:
    quoted_script = quote(script)
    _safe_action_run_id(action_run_id)
    return (
        "ANSIBLE_POWERED_ACTION_ROOT=${ANSIBLE_POWERED_ACTION_ROOT:-/var/tmp/ansible-powered/actions} "
        f"nohup sh -c {quoted_script} >/dev/null 2>&1 & "
        'printf "%s\\n" "$!"'
    )


def build_privileged_portable_start_command(action_run_id: str, script: str) -> str:
    start_command = build_portable_start_command(action_run_id, script)
    return (
        'if [ "$(id -u)" -eq 0 ]; then '
        f"{start_command}; "
        "else "
        f"sudo -n sh -c {quote(start_command)}; "
        "fi"
    )


def build_process_monitor_command(root_pid: int) -> str:
    if root_pid < 1:
        raise ValueError("root_pid must be positive")
    return f"ps -eo pid=,ppid=,pcpu=,rss=,comm=,args= # root_pid={root_pid}"


def build_action_snapshot_command(action_run_id: str, root_pid: int, *, log_lines: int = 20) -> str:
    action_run_id = _safe_action_run_id(action_run_id)
    if root_pid < 1:
        raise ValueError("root_pid must be positive")
    action_dir = quote(f"/var/tmp/ansible-powered/actions/{action_run_id}")
    return "\n".join(
        [
            f"ACTION_DIR={action_dir}",
            'printf "__STATUS__\\n"',
            'cat "$ACTION_DIR/status.json" 2>/dev/null || true',
            'printf "\\n__RESULT__\\n"',
            'cat "$ACTION_DIR/result.json" 2>/dev/null || true',
            'printf "\\n__PS__\\n"',
            build_process_monitor_command(root_pid),
            'printf "\\n__STDOUT__\\n"',
            f'tail -n {max(1, log_lines)} "$ACTION_DIR/stdout.log" 2>/dev/null || true',
            'printf "\\n__STDERR__\\n"',
            f'tail -n {max(1, log_lines)} "$ACTION_DIR/stderr.log" 2>/dev/null || true',
        ]
    )


def build_privileged_action_snapshot_command(action_run_id: str, root_pid: int, *, log_lines: int = 20) -> str:
    snapshot_command = build_action_snapshot_command(
        action_run_id,
        root_pid,
        log_lines=log_lines,
    )
    return (
        'if [ "$(id -u)" -eq 0 ]; then '
        f"{snapshot_command}; "
        "else "
        f"sudo -n sh -c {quote(snapshot_command)}; "
        "fi"
    )


def build_ssh_exec_command(
    host: CanonicalHost,
    remote_command: str,
    *,
    connect_timeout: float = DEFAULT_SSH_CONNECT_TIMEOUT_SECONDS,
) -> list[str]:
    destination = host.connection.hostname
    if host.connection.user:
        destination = f"{host.connection.user}@{destination}"

    command = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "NumberOfPasswordPrompts=0",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        f"ConnectTimeout={connect_timeout:g}",
        "-p",
        str(host.connection.port),
    ]
    if host.connection.private_key_file:
        command.extend(["-i", host.connection.private_key_file])
    command.extend([destination, remote_command])
    return command


async def run_remote_command(
    host: CanonicalHost,
    remote_command: str,
    *,
    connect_timeout: float = DEFAULT_SSH_CONNECT_TIMEOUT_SECONDS,
    timeout: float = 10.0,
) -> RemoteCommandResult:
    command = build_ssh_exec_command(
        host,
        remote_command,
        connect_timeout=connect_timeout,
    )
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
    except TimeoutError:
        process.kill()
        await process.communicate()
        return RemoteCommandResult(124, "", "remote command timed out")
    except OSError as exc:
        return RemoteCommandResult(255, "", str(exc))

    return RemoteCommandResult(
        process.returncode,
        stdout.decode(errors="replace"),
        stderr.decode(errors="replace"),
    )


async def start_package_upgrade_action(
    host: CanonicalHost,
    *,
    dry_run: bool = False,
    connect_timeout: float = DEFAULT_SSH_CONNECT_TIMEOUT_SECONDS,
) -> StartedAction:
    action_run_id = f"packages-upgrade-{uuid4().hex[:12]}"
    script = build_package_upgrade_script(action_run_id, dry_run=dry_run)
    result = await run_remote_command(
        host,
        build_privileged_portable_start_command(action_run_id, script),
        connect_timeout=connect_timeout,
        timeout=max(10.0, connect_timeout + 5.0),
    )
    if result.returncode != 0:
        message = result.stderr.strip() or result.stdout.strip() or f"ssh exited with {result.returncode}"
        raise RuntimeError(message)
    try:
        root_pid = int(result.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError) as exc:
        raise RuntimeError(f"could not read remote action pid: {result.stdout!r}") from exc
    return StartedAction(action_run_id=action_run_id, root_pid=root_pid)


async def collect_action_snapshot(
    host: CanonicalHost,
    action_run_id: str,
    root_pid: int,
    *,
    connect_timeout: float = DEFAULT_SSH_CONNECT_TIMEOUT_SECONDS,
) -> RemoteCommandResult:
    return await run_remote_command(
        host,
        build_privileged_action_snapshot_command(action_run_id, root_pid),
        connect_timeout=connect_timeout,
        timeout=max(10.0, connect_timeout + 5.0),
    )



def parse_process_tree_sample(ps_output: str, root_pid: int) -> ProcessTreeSample:
    if root_pid < 1:
        raise ValueError("root_pid must be positive")

    processes: dict[int, tuple[int, float, int]] = {}
    children_by_parent: dict[int, list[int]] = {}
    for line in ps_output.splitlines():
        fields = line.split(maxsplit=5)
        if len(fields) < 4:
            continue
        try:
            pid = int(fields[0])
            ppid = int(fields[1])
            cpu_percent = float(fields[2])
            rss_kib = int(fields[3])
        except ValueError:
            continue
        processes[pid] = (ppid, cpu_percent, rss_kib)
        children_by_parent.setdefault(ppid, []).append(pid)

    if root_pid not in processes:
        return ProcessTreeSample(root_pid, 0, 0.0, 0, ())

    selected: set[int] = set()
    stack = [root_pid]
    while stack:
        pid = stack.pop()
        if pid in selected:
            continue
        selected.add(pid)
        stack.extend(children_by_parent.get(pid, ()))

    return ProcessTreeSample(
        root_pid=root_pid,
        process_count=len(selected),
        cpu_percent=sum(processes[pid][1] for pid in selected),
        rss_kib=sum(processes[pid][2] for pid in selected),
        pids=tuple(sorted(selected)),
    )


def _safe_action_run_id(value: str) -> str:
    if not value:
        raise ValueError("action_run_id cannot be empty")
    if not all(character.isalnum() or character in "._-" for character in value):
        raise ValueError("action_run_id may contain only letters, digits, '.', '_' and '-'")
    return value
