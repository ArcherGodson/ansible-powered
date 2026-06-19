# Concept

Existing infrastructure configuration is a living source of truth, but it is not
a user interface.

This project treats Ansible inventory as a valuable historical and operational
source, while acknowledging that real inventories often contain inconsistent
names, inherited assumptions, legacy variables, partial metadata, and implicit
team knowledge.

The application should not require a perfectly clean inventory before it becomes
useful. Instead, it should observe, interpret, explain, and gradually help users
build a better operational model.

## Operating Philosophy

The project is a companion to existing IaC, not an immediate replacement.

It should allow current engineers to keep working with familiar Ansible
structures while making infrastructure easier to search, understand, and operate
from a terminal interface.

The product value is not only faster SSH access. The larger value is converting
implicit infrastructure knowledge into an explicit, reviewable, and stable model.

## Interpretation Over Assumption

The application may make reasonable assumptions when the meaning is obvious, but
it must make those assumptions visible.

When meaning is ambiguous, the application may continue with the most likely
interpretation, but it should highlight the uncertainty and add it to a review
workflow.

When meaning affects safety, access, or production risk, the application should
require explicit user approval before treating the interpretation as accepted.

## Data Truth Levels

The application should distinguish between different kinds of knowledge:

- Raw data: inventory output, groups, host variables, and facts as provided by
  external sources.
- Inferred data: values guessed by interpretation rules or heuristics.
- Approved data: mappings and interpretations accepted by the user.
- Overrides: explicit local corrections or preferences.

These layers must not be collapsed into one undifferentiated set of fields.

## Explainability

For any value in the canonical model, the application should be able to answer:

- What is the value?
- Where did it come from?
- Which rule produced it?
- Was it inferred or approved?
- How confident is the application?
- Which hosts or actions depend on it?

Trust in the tool depends on being able to inspect these answers.

## TUI-first

The terminal user interface is the primary product surface.

The application should feel like an infrastructure workspace, not like a CLI
command collection with a visual wrapper. Workflows, navigation, search,
inspection, approval, and action execution should be designed around an
interactive terminal experience.

