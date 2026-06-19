"""Application entry point."""

from __future__ import annotations

import argparse
from pathlib import Path

from .interpreter import interpret_inventory
from .inventory import InventoryLoadError, load_ansible_inventory, load_inventory_file


def main() -> None:
    parser = argparse.ArgumentParser(prog="ansible-powered")
    parser.add_argument(
        "--inventory-json",
        type=Path,
        help="Path to JSON output compatible with `ansible-inventory --list`.",
    )
    parser.add_argument(
        "-i",
        "--inventory",
        help="Inventory path passed to ansible-inventory.",
    )
    args = parser.parse_args()

    try:
        snapshot = (
            load_inventory_file(args.inventory_json)
            if args.inventory_json
            else load_ansible_inventory(args.inventory)
        )
    except InventoryLoadError as exc:
        print(f"Inventory load failed: {exc}")
        raise SystemExit(2) from exc

    inventory = interpret_inventory(snapshot)

    try:
        from .tui import InfrastructureApp
    except ModuleNotFoundError as exc:
        if exc.name == "textual":
            print("Textual is not installed. Install project dependencies to run the TUI.")
            raise SystemExit(2) from exc
        raise

    InfrastructureApp(inventory).run()
