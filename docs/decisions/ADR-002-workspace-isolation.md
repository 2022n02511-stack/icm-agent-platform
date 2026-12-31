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

## Human Workspace Access and Governance

Human access to a shared workspace is governed by explicit workspace memberships.

The platform distinguishes four roles:

- OWNER: Full workspace governance and content access.
- ADMIN: Day-to-day membership administration and content access, subject to OWNER-only restrictions.
- EDITOR: Read and modify workspace content without governance authority.
- VIEWER: Read-only workspace access.

The workspace records an immutable founding OWNER identity. The founding OWNER cannot be demoted or revoked by another member. Multiple active OWNERs are permitted, but a workspace must retain at least one active OWNER.

ADMINs cannot assign, demote, or revoke OWNER and ADMIN memberships. Only OWNERs may promote another member to OWNER (ownership transfer), or archive and restore a workspace.

These roles govern human workspace access. They do not grant agents tool permissions or automatically designate members as tool approvers.

Human content authorization is enforced at human-facing application boundaries. Internal execution operations continue to use execution-specific authorization, pinned workspace snapshots, and isolated materialized environments.

The membership model is implemented independently of any particular HTTP framework or user interface.

### Consequences

- Workspace governance has explicit and auditable ownership.
- Human content permissions are distinct from agent execution permissions.
- EDITOR and VIEWER restrictions can be enforced consistently at future content-access boundaries.
- Internal execution infrastructure does not accidentally inherit human membership permissions.