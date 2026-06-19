# Architecture

The application is organized around continuous interpretation of existing
Ansible inventory into a stable canonical infrastructure model.

```text
Ansible inventory
        |
        v
Inventory source
        |
        v
Raw snapshot
        |
        v
Interpreter + interpretation rules
        |
        v
Canonical model
        |
        v
Diffs, proposals, approvals, overrides
        |
        v
TUI + action system
```

## Main Components

### InventorySource

Reads infrastructure data from external systems.

The first source is Ansible inventory, preferably through `ansible-inventory`
output rather than direct dependency on Ansible internals.

### InventorySnapshot

Stores raw inventory output and metadata about when and how it was collected.

Snapshots allow the application to detect changes, explain interpretation
results, and compare current state with previous state.

### InterpretationRules

Describe how raw inventory data maps into the canonical model.

Rules may be user-defined, auto-generated, or accepted from proposals. They must
be inspectable and portable.

### InventoryInterpreter

Converts raw snapshots into canonical infrastructure entities.

It applies interpretation rules, computes confidence, records field provenance,
and marks ambiguity or sensitivity.

### InventoryDiffEngine

Compares snapshots, normalized models, and rules.

It detects newly added hosts, removed hosts, changed fields, new variables,
renamed concepts, and interpretation drift.

### ProposalEngine

Creates reviewable proposals from detected changes or ambiguous interpretations.

Examples:

- Treat `site` as `location`.
- Treat group `docker_hosts` as capability `docker`.
- Mark `proxmox_lxc` hosts as kind `lxc`.
- Review changed `ansible_user` for production hosts.

### ApprovalStore

Stores user decisions.

Approvals should be separate from raw data and from inferred data. A future
writeback mechanism may use approvals, but early versions should not modify
upstream IaC sources directly.

### CanonicalInventoryStore

Stores the normalized model used by the TUI and action system.

The canonical model should remain stable even when raw inventory is messy or
historical.

### ActionRegistry

Defines available operational actions.

Each action should declare:

- Required target capabilities.
- Risk level.
- Whether confirmation is required.
- Whether a PTY is required.
- Whether privilege escalation is required.
- Audit behavior.
- Whether it supports multiple targets.

### ActionRunner

Starts operational actions without requiring an interactive terminal.

The first runner strategy is a portable SSH-launched wrapper that writes its
state into a remote action directory:

```text
/var/tmp/ansible-powered/actions/<action-run-id>/
  pid
  status.json
  stdout.log
  stderr.log
  result.json
```

The wrapper is responsible for non-interactive execution, durable logs, exit
status, and a compact result file. A future `systemd-run` backend should be
preferred where available because transient units provide stronger lifecycle
tracking and journal integration.

### ActionMonitor

Observes action progress without attaching a terminal.

The portable monitor reads a `ps` process table snapshot over SSH and builds the
process tree from the recorded root PID. It reports aggregate CPU percent, RSS
memory, process count, and child PIDs. The TUI should show this telemetry
together with the action phase from `status.json` and recent log tails.

### PackageUpgradeAction

The initial action is `packages.upgrade`.

For Debian/Ubuntu hosts it runs `apt-get update` followed by non-interactive
`apt-get upgrade`. Package configuration prompts must preserve local
configuration by default:

```text
DEBIAN_FRONTEND=noninteractive
Dpkg::Options::=--force-confdef
Dpkg::Options::=--force-confold
```

The action is high risk, requires confirmation, requires privilege escalation,
and records whether `/var/run/reboot-required` exists after completion.

### TransportLayer

Executes operations against targets.

The initial transport is SSH. Docker and LXC workflows should initially be
modeled as SSH-accessible capabilities on hosts rather than direct API
integrations.

### TUI

Primary user interface.

The TUI should expose hosts, groups, search, metadata, raw variables,
interpretation explanations, pending proposals, approvals, and actions.

## Data Layers

### Raw

Data received from Ansible or other external sources without modification.

Examples: inventory output, groups, host variables, facts.

### Inferred

Data guessed by interpretation rules or heuristics.

Examples: environment, location, owner, host kind, runtime capabilities.

### Approved

Data or rules confirmed by the user.

Approved data carries more trust than inferred data, but should remain
traceable to its source.

### Overrides

Explicit local corrections or preferences.

Overrides should be visible and explainable because they can diverge from
upstream IaC.

## Ambiguity Policy

### Obvious

The application may apply the interpretation automatically and notify the user.

Example: `env: prod` maps to `environment: prod`.

### Ambiguous

The application may assume the most likely interpretation, highlight it, and add
it to the interpretation review workflow.

Example: `site: msk` may mean location, datacenter, or custom label.

### Dangerous

The application must require explicit approval.

Examples:

- SSH user changed.
- SSH address changed.
- SSH port changed.
- Bastion or jump host changed.
- `become` policy changed.
- A host moved into or out of production.
- Criticality changed.
- A destructive action is requested.

## Source Ownership Boundary

Initial versions may read and interpret existing infrastructure configuration,
but must not directly modify upstream IaC sources.

The application stores local interpretation rules, approvals, overrides, and
proposals. Any future writeback mechanism must be explicit, reviewable, and
reversible.

## Operational Boundary

The tool performs operational actions through SSH and SSH-accessible runtimes
first.

Docker, LXC, and VM-related actions are initially modeled as capabilities
discovered on or associated with SSH-accessible hosts.

Direct integration with hypervisors, Docker APIs, LXD APIs, cloud APIs, or
Kubernetes APIs is deferred until the canonical model and action system are
stable.

## Interface Boundary

The primary interface is a terminal user interface.

Small diagnostic or automation commands may appear later, but core workflows and
information architecture are designed TUI-first.

## Suggested Initial Python Stack

- Textual for the TUI.
- Rich for rendering tables, logs, tracebacks, and terminal formatting.
- AsyncSSH for SSH transport and concurrent command execution.
- Pydantic for typed configuration and canonical entities.
- SQLite for local cache, snapshots, approvals, history, and audit records.
