# ADR-001: Stable Agent Identity and Immutable Revisions

- Status: Accepted
- Date: 2026-12-23

## Context

Agents evolve over time. Their configuration, instructions, runtime preferences, and metadata may change.

Tasks also evolve as requirements and acceptance criteria change.

If these changes overwrite existing definitions, historical executions become difficult to reproduce and audit.

## Decision

Agent identity is stable.

An Agent has a permanent platform identity and an ordered sequence of immutable configuration revisions.

Task identity is also stable, with immutable task revisions.

Changing an agent or task creates a new revision rather than modifying an existing revision.

Every execution references the exact agent revision and task revision it used.

## Consequences

- Agent identity survives configuration changes.
- Historical executions retain their original definitions.
- Configuration changes are auditable.
- Reproducibility improves.
- Revision management becomes an explicit platform responsibility.
- Mutable configuration must never silently alter an existing revision.

## Alternatives Considered

### Mutable Agent and Task Definitions

Rejected because historical execution records could no longer reliably identify the definitions used.

### New Identity for Every Configuration Change

Rejected because it would fragment one logical agent into unrelated identities and complicate history and orchestration.