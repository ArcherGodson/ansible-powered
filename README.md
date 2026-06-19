# ansible-powered

Current version: `0.24.3`

TUI-first workspace for understanding and operating existing infrastructure
managed through Ansible and SSH-accessible systems.

The project is not intended to replace Ansible at the start. It reads existing
inventory, preserves raw host variables, builds an explainable canonical model,
and uses that model to provide fast and safe terminal workflows for servers,
VMs, LXC containers, and Docker hosts.

## Goals

- Provide a terminal user interface for browsing and operating infrastructure.
- Reuse existing Ansible inventory and `hostvars` without requiring an immediate
  rewrite of current IaC practices.
- Build a stable canonical model on top of historical inventory data.
- Detect inventory changes over time and surface meaningful interpretation
  changes to the user.
- Help teams migrate gradually from implicit infrastructure knowledge to an
  explicit, explainable operational model.

## Non-goals

- Replace Ansible as a configuration management system.
- Automatically rewrite inventory, `group_vars`, or `host_vars` in early
  versions.
- Become a secrets manager, monitoring platform, CMDB, or cloud control plane.
- Provide a web UI as a primary interface.
- Hide ambiguous or sensitive infrastructure assumptions from the user.

## Core Ideas

- Raw Ansible inventory is input, not the internal architecture.
- `hostvars` are preserved for inspection, debugging, and compatibility.
- The application works through a canonical infrastructure model.
- Every inferred field should be explainable.
- Ambiguity is tolerated, but it must be visible.
- Sensitive interpretation changes require explicit approval.
- Operational actions should have declared capabilities, risk level, and
  confirmation policy.

## Project Boundaries

This project is intentionally TUI-first and Ansible-adjacent.

It reads existing Ansible inventory, preserves raw `hostvars`, builds an
explainable canonical model, and uses that model to provide SSH-based
operational workflows.

It does not initially replace Ansible, rewrite inventory files, manage secrets,
act as monitoring, act as a CMDB, or directly control cloud, Kubernetes, or
provider APIs.

These are initial product boundaries, not permanent limitations. Future
expansion should happen through explicit design decisions after the canonical
model, interpretation workflow, and action system are stable.

## Initial Scope

- Read Ansible inventory as the primary data source.
- Normalize raw inventory into application-owned entities.
- Watch or refresh inventory during application runtime.
- Detect changed, missing, new, or ambiguous metadata.
- Store interpretation rules, approvals, overrides, cache, and history locally.
- Provide a TUI for hosts, groups, metadata, interpretation status, and actions.
- Open SSH sessions using interpreted connection data.
- Run controlled SSH-based actions on one or more targets.
- Support Docker and LXC workflows through SSH-accessible hosts first.

## Development

Create a virtual environment and install the package with UI dependencies:

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[dev]"
```

Run the TUI against a live Ansible inventory:

```bash
ansible-powered -i ./inventory
```

Or run it against a saved `ansible-inventory --list` JSON file:

```bash
ansible-powered --inventory-json ./inventory.json
```

Core tests do not require TUI dependencies:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests
```

## Versioning

Versioning policy is documented in [VERSIONING.md](VERSIONING.md).

The project owner sets major versions manually. Codex increments minor versions
for behavior or logic changes and patch versions for cosmetic or documentation
changes.

## First Run

From the project directory:

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[dev]"
```

If you already have an Ansible inventory, start the TUI directly from it:

```bash
ansible-powered -i ./inventory
```

For a safer first check, save Ansible inventory output to JSON and run the TUI
against that snapshot:

```bash
ansible-inventory -i ./inventory --list > inventory.json
ansible-powered --inventory-json ./inventory.json
```

If the console script is not available yet, run the module through
`PYTHONPATH`:

```bash
PYTHONPATH=src python -m ansible_powered.app --inventory-json ./inventory.json
```

The current prototype opens a TUI with:

- a host table;
- a left status indicator column;
- interpreted connection data;
- lazily collected host facts in the details panel;
- inferred kind, environment, location, and capabilities;
- raw host variables for the selected host;
- interpretation provenance for the host kind.

TUI controls:

```text
g  toggle grouping
f  open grouping field selector
s  open sorting field selector
r  reverse sorting direction
v  open visible fields checklist
a  open actions for selected host
Enter  force fact collection for selected host
Left/Right  scroll table horizontally by 8 characters
o  start/stop host status collection
p  open settings
q  quit
```

Right-click a host row to open actions for that host.

Collected facts are fetched lazily for the selected host through non-interactive
SSH and cached according to the configured fact cache TTL. Moving away from a
host and back within that window reuses the cached facts instead of asking the
remote host again. Press `Enter` to force collection for the selected host.
When status collection is enabled, a host that transitions into `online` or
`slow host` starts fact collection automatically in the background.
Reachable hosts are also re-queued for fact collection when their fact cache TTL
expires. Fact collection runs through a persistent worker queue with configurable
concurrency, so reachable hosts are queued immediately and processed in parallel
without spawning an unbounded number of SSH sessions. Set `Fact collection
timeout` to `0` to disable the global fact collection timeout.
The host details panel shows when the next fact collection is scheduled.
It also shows the enabled fact groups, which helps diagnose why a fact is or is
not present.

Collected facts can also be used as table fields, sort fields, and grouping
fields. Available fact fields are:

```text
fact:hostname
fact:kernel
fact:uptime
fact:uptime_since
fact:load
fact:memory
fact:root_fs
fact:reboot_required
fact:os_pretty_name
fact:outdated_packages
fact:private_ipv4
fact:docker_ipv4
fact:external_ipv4
fact:passwordless_sudo
fact:ssh_password_authentication
fact:ssh_permit_root_login
fact:ssh_permit_empty_passwords
fact:ufw_status
fact:nginx_server_tokens
fact:docker_version
fact:podman_version
fact:nginx_present
fact:nginx_enabled
fact:nginx_version
fact:apache_version
fact:httpd_version
fact:python_version
fact:node_version
fact:pm2_version
fact:php_version
fact:java_version
fact:go_version
fact:postgres_version
fact:mysql_version
fact:redis_version
fact:mongodb_version
fact:openvpn_version
fact:wireguard_version
fact:pritunl_version
fact:tailscale_version
fact:jumpserver_version
fact:stack_summary
fact:largest_dir
```

Manual field selection is saved in settings. Multi-value choices use modal
dialogs:

```text
v  choose visible fields with checkboxes
f  choose grouping field from a selector
s  choose sorting field from a selector
```

Incoming data should not disturb navigation. Collected facts update existing
cells in place and do not automatically add new table columns while you are
moving through the table. Choose fact columns explicitly with `v` when you want
them visible. Moving the cursor only changes the displayed host; fact collection
is driven by the background reachable-host queue or by an explicit `Enter`.

Settings are versioned. When a new default fact group appears, older settings
are migrated by appending the missing default group so future collections can
include the new facts. Manual visible field selection is intentionally preserved:
new fact fields become available in the `v` modal, but are not added to the
table without an explicit user choice.

Some fact groups are intentionally opt-in. The `storage` group contains heavier
filesystem inspection such as `fact:largest_dir`, so it is available in
settings but is not part of the default collection policy. Older settings that
received `storage` through migration are corrected back to the safe default.

Status collection is opt-in. When enabled, the application periodically checks
the interpreted SSH address and port for each host and displays an unlabeled dot:

```text
green   online
yellow  slow host
red     offline
orange  connection error
gray    unknown or collection disabled
```

Host polling is asynchronous and runs through a configurable worker pool. Use
`Host poll concurrency` in settings to control how many hosts are checked in
parallel during each status pass.

When status progress is enabled, the dot shape shows remaining time before the
next meaningful check. For hosts that are not reachable yet, it counts down to
the next status check. For `online` and `slow host`, it counts down to the next
fact refresh. The shape moves through full, three-quarter, half, quarter, and
empty circle as the interval runs out.

Slow hosts are successful connections that exceed the configured slow-host
threshold. Open settings with `p` to adjust status collection, status progress,
status timeout, and the slow-host threshold.

The header subtitle can also show local network throughput as `DL` and `UL`.
This reads local interface counters, not remote host traffic. Disable it with
`Show network traffic` in settings.

## Operational Actions

The action system starts with `packages.upgrade`, a high-risk action intended
for explicit confirmation before execution. The first implementation target is
Debian/Ubuntu through `apt-get`.

The generated package upgrade wrapper is non-interactive and keeps local config
files by default:

```text
DEBIAN_FRONTEND=noninteractive
apt-get -y -o Dpkg::Options::="--force-confdef" \
  -o Dpkg::Options::="--force-confold" upgrade
```

Actions are designed to run without an attached terminal. The portable runner
uses a remote action directory with `pid`, `status.json`, `stdout.log`,
`stderr.log`, and `result.json`. Monitoring is based on the recorded root PID
and a `ps` process tree snapshot, allowing the UI to show aggregate CPU, memory,
process count, phase, and recent log output.

Open actions with `a` or right-click a host row. If an action run already exists
in the current application session, `a` reconnects to the latest run. The
monitor has `Actions` and `New` buttons for switching to another run or starting
another `packages.upgrade`; the confirmation dialog starts in dry-run mode by
default.

Open settings with `p` to adjust:

- grouping and sorting;
- ignored group handling;
- enabled fact groups: base, packages, network, security, stack, storage;
- status collection timeout, progress, interval, host poll concurrency, and
  slow-host threshold;
- fact cache TTL, fact collection timeout, fact collection concurrency, and SSH
  connect timeout;
- raw value display limit, host details debounce, and network traffic refresh
  interval.

View settings are saved by default to:

```text
~/.config/ansible-powered/settings.json
```

Set `ANSIBLE_POWERED_CONFIG_DIR` to use another settings directory during
development or testing.

Quit the TUI with `q`.

## Deferred Explicitly

These capabilities may be added later, but only as deliberate design decisions:

- Writing approved improvements back to Ansible inventory.
- Sharing interpretation rules between users or teams.
- Integrating with CMDB, monitoring, asset, or secrets systems.
- Direct cloud provider, hypervisor, Docker API, LXD API, or Kubernetes API
  integration.
- Higher-level remediation workflows.
- Team/server mode.
