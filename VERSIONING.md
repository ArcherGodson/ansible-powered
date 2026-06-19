# Versioning

The project uses semantic versioning in the form:

```text
MAJOR.MINOR.PATCH
```

## Ownership

The project owner sets `MAJOR` versions manually.

Codex may update:

- `MINOR` when application behavior, data model, workflows, TUI logic, settings,
  actions, or interpretation logic change.
- `PATCH` when changes are cosmetic, textual, formatting-only, or otherwise do
  not affect behavior.

## Current Version

The source of truth for the package version is:

```text
src/ansible_powered/__init__.py
```

`pyproject.toml` reads the package version dynamically from that file.

## Examples

Minor version changes:

- Adding a new TUI workflow.
- Adding or changing grouping, sorting, filtering, or visible field behavior.
- Adding fact collection, caching, status collection, or interpretation logic.
- Changing persisted settings shape.

Patch version changes:

- Fixing copy in documentation.
- Adjusting visual styling without changing behavior.
- Renaming comments or improving formatting.
- Fixing typos.

