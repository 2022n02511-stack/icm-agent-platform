# ADR-002: Shared Workspace Ownership and Execution Isolation

- Status: Accepted
- Date: 2026-12-23

## Context

Multiple agents may need to work with the same ICM workspace.

Sharing a workspace is useful for collaboration, common instructions, and shared project context.

However, allowing multiple executions to modify the same working files directly introduces race conditions, accidental overwrites, and unclear artifact provenance.

## Decision

Workspace ownership is shared.

Multiple agents may reference the same logical workspace.

Each execution receives an isolated working environment based on an identified workspace snapshot.

Changes made during execution remain isolated until explicitly published or merged.

Cross-agent collaboration uses controlled mechanisms:

- Explicit artifact publication.
- Versioned artifact references.
- Controlled workspace updates.
- Version checks before merging.
- Conflict detection and resolution.

Sharing a workspace does not grant unrestricted concurrent write access.

## Consequences

- Agents can share context without sharing mutable execution state.
- Execution results have identifiable provenance.
- Concurrent changes require explicit coordination.
- Workspace snapshotting and version tracking become platform responsibilities.
- Artifact publication becomes a primary collaboration mechanism.

## Alternatives Considered

### Exclusive Workspace Ownership

Rejected because it unnecessarily prevents multiple agents from using the same logical workspace.

### Shared Mutable Filesystem

Rejected because concurrent writes can cause data loss, inconsistent results, and difficult-to-audit changes.

### Fully Independent Workspace Copies Without Publication

Rejected because it makes collaboration and controlled sharing unnecessarily difficult.