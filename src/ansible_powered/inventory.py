"""Ansible inventory loading helpers."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from .models import InventorySnapshot


class InventoryLoadError(RuntimeError):
    """Raised when inventory cannot be loaded."""


def load_inventory_file(path: Path) -> InventorySnapshot:
    """Load a JSON file shaped like `ansible-inventory --list` output."""

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise InventoryLoadError(f"Cannot read inventory file {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise InventoryLoadError(f"Inventory file {path} is not valid JSON: {exc}") from exc

    if not isinstance(raw, dict):
        raise InventoryLoadError("Inventory JSON root must be an object")

    return InventorySnapshot(source=str(path), raw=raw)


def load_ansible_inventory(inventory: str | None = None) -> InventorySnapshot:
    """Collect inventory through ansible-inventory."""

    command = ["ansible-inventory", "--list"]
    if inventory:
        command.extend(["-i", inventory])

    try:
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as exc:
        raise InventoryLoadError("ansible-inventory executable was not found") from exc

    if result.returncode != 0:
        message = result.stderr.strip() or result.stdout.strip()
        raise InventoryLoadError(f"ansible-inventory failed: {message}")

    try:
        raw: Any = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise InventoryLoadError(f"ansible-inventory returned invalid JSON: {exc}") from exc

    if not isinstance(raw, dict):
        raise InventoryLoadError("ansible-inventory JSON root must be an object")

    return InventorySnapshot(source=inventory or "ansible-inventory", raw=raw)

