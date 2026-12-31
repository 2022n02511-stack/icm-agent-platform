# Domain Model — Architecture v1

## 1. Purpose

Define the canonical domain concepts, relationships, lifecycle rules, and invariants of the ICM Agent Platform.

The domain model is independent of execution frameworks, model providers, databases, and transport protocols.

## 2. Core Concepts

### Agent

An agent is a persistent identity representing an executable worker.

An agent has:
- A stable, platform-generated identity.
- One or more immutable configuration revisions.
- A reference to its ICM workspace.
- Optional runtime preferences and capability requirements.
- Optional metadata and descriptive information.

Changing an agent configuration creates a new revision. It does not create a new agent identity.

### Workspace

A workspace is the structured working environment associated with ICM.

A workspace has:
- A stable identity.
- A discoverable ICM structure.
- Evolving content and files.
- A content version or fingerprint.
- Optional captured snapshots.

Multiple agents may reference the same workspace.

Sharing a workspace does not imply sharing an execution environment or unrestricted write access.

#### Human Workspace Membership

A human workspace membership represents an individual human principal's access to a workspace.

A membership has:
- A stable identity.
- A workspace identity.
- A human principal identity.
- A workspace role.
- An ACTIVE or REVOKED status.
- Creation and update timestamps.

A principal may have at most one membership per workspace. Revoking a membership preserves its identity and history. Reactivating a membership does not create a new membership identity.

Workspace roles are:

| Role | Permissions |
|---|---|
| OWNER | Full workspace access and governance authority. |
| ADMIN | Workspace content access and day-to-day membership administration, subject to OWNER-only restrictions. |
| EDITOR | Read and modify workspace content. Cannot administer membership or workspace governance. |
| VIEWER | Read-only workspace content access. Cannot modify content or administer membership. |

Governance permissions are distinct from content permissions:

- Only OWNERs may assign or remove OWNER and ADMIN roles.
- ADMINs may manage EDITOR and VIEWER memberships.
- Only OWNERs may promote another member to OWNER (ownership transfer), or archive and restore a workspace.
- ADMIN does not automatically confer tool-approval authority.
- Tool approver designation is a separate authorization mechanism.

The founding OWNER identity is immutable and recorded on the workspace itself. The founding OWNER cannot be demoted or revoked by another member, but may voluntarily leave after another active OWNER exists.

Membership roles describe human access. They do not grant agents permissions to invoke tools or bypass execution security policies.

### Task

A task describes a unit of work an agent is expected to perform.

A task has:
- A stable identity.
- One or more immutable revisions.
- A task description and relevant constraints.
- Optional acceptance criteria, budgets, and deadlines.

Changes to task requirements create a new revision.

### Runtime

A runtime is an execution system capable of running agents.

Examples include LangGraph, Google ADK, OpenAI Agents SDK, and Claude Agent SDK.

A runtime descriptor identifies:
- Runtime type.
- Implementation and version.
- Supported capabilities.
- Configuration requirements.

Runtime identity is separate from model-provider identity.

### Model Provider

A model provider supplies the model used during execution.

Examples include OpenAI, Anthropic, and Google.

The provider and model selection are execution configuration, not the identity of the runtime.

### Execution

An execution is one attempt to perform a specific task using a specific agent configuration.

An execution references:
- Agent identity and exact agent revision.
- Task identity and exact task revision.
- Workspace identity and captured snapshot or content fingerprint.
- Runtime descriptor and version.
- Model-provider and model configuration snapshot.
- Execution status and timestamps.
- Result or failure information.

An execution is a distinct record. Retrying work creates another execution rather than rewriting the previous attempt.

### Execution Event

An event is an immutable record of something that happened during an execution.

An event contains:
- Event identity.
- Execution identity.
- Monotonically increasing sequence number within that execution.
- Event type.
- Timestamp.
- Source.
- Structured payload.

Events are append-only.

### Artifact

An artifact is an output produced or registered by an execution.

An artifact records:
- Artifact identity.
- Type and storage reference.
- Producing execution.
- Creation time.
- Version or content fingerprint where applicable.
- Publication state and provenance.

Artifacts may be shared between agents through explicit publication.

### Checkpoint

A checkpoint is a reference to execution state saved by a runtime.

The platform stores checkpoint metadata and references. Runtime-specific checkpoint contents remain opaque and owned by the runtime.

A checkpoint is not an execution event, conversation transcript, or artifact.

### Workflow

A workflow describes coordination between multiple tasks or agents.

A workflow may define:
- Nodes and dependencies.
- Execution ordering.
- Conditional transitions.
- Coordination and failure behavior.

A WorkflowRun represents one attempt to execute a workflow.

Workflow execution builds on individual executions and does not replace their identity or lifecycle.

## 3. Relationships

- One Agent has many Agent Revisions.
- One Task has many Task Revisions.
- One Workspace may be referenced by many Agents.
- One Workspace Snapshot may be referenced by many Executions.
- One Agent Revision may be referenced by many Executions.
- One Task Revision may be referenced by many Executions.
- One Execution produces many Events and may produce many Artifacts.
- One Execution may reference multiple Checkpoints.
- One Workflow may have many WorkflowRuns.
- One WorkflowRun coordinates multiple Executions.
- One Workspace has many Human Workspace Memberships.
- One Human Principal may have memberships in many Workspaces.
- Each Workspace has one immutable founding OWNER identity.
- Workspace membership roles govern human access and are independent of agent tool permissions.

## 4. Execution Lifecycle

Canonical execution statuses:

| Status | Meaning |
|---|---|
| CREATED | Execution record has been created. |
| VALIDATING | Inputs and execution requirements are being validated. |
| QUEUED | Execution is waiting to be scheduled. |
| RUNNING | Runtime is actively executing the work. |
| COMPLETED | Execution finished successfully. |
| FAILED | Execution ended with an error. |
| CANCELLED | Execution was explicitly cancelled. |
| INTERRUPTED | Execution stopped unexpectedly or lost its runtime. |
| RECOVERING | Platform is attempting an explicitly supported recovery. |

Terminal statuses are COMPLETED, FAILED, CANCELLED, and INTERRUPTED.

Recovery does not silently convert an interrupted execution into a successful one. Recovery behavior must be explicit and auditable.

## 5. Event Vocabulary

Initial event types include:

- execution.created
- execution.validating
- execution.queued
- execution.started
- execution.completed
- execution.failed
- execution.cancelled
- execution.interrupted
- agent.started
- agent.completed
- tool.called
- tool.completed
- tool.failed
- permission.requested
- permission.denied
- approval.required
- checkpoint.created
- artifact.created
- artifact.published
- runtime.interrupted

The event vocabulary may evolve, but existing event records remain immutable.

## 6. Domain Invariants

1. Agent identity remains stable across configuration revisions.
2. Agent revisions are immutable.
3. Task revisions are immutable.
4. Every execution pins an exact agent revision.
5. Every execution pins an exact task revision.
6. Every execution records the workspace version or snapshot it used.
7. Runtime and model provider are independent dimensions.
8. Runtime capabilities are discovered or explicitly declared, not assumed.
9. Execution history is append-only.
10. Events are immutable and ordered within each execution.
11. Checkpoint contents remain runtime-owned and opaque.
12. Shared workspaces do not grant unrestricted concurrent writes.
13. Failed, cancelled, and interrupted executions remain distinct.
14. Platform security policy is authoritative over runtime requests.
15. Artifacts retain provenance linking them to their producing execution.
16. Workspace membership is unique per workspace and human principal.
17. Revoked memberships retain their identity and history.
18. Only active HUMAN principals may hold active workspace memberships.
19. Every workspace has a recorded founding OWNER.
20. The founding OWNER cannot be demoted or revoked by another member.
21. Every workspace must retain at least one active OWNER.
22. ADMIN permissions do not include OWNER-only governance operations.
23. EDITOR and VIEWER roles do not grant membership-management authority.
24. VIEWER access is read-only.
25. Human workspace permissions are independent of agent tool authorization and approval policies.

## 7. Architectural Independence

The domain layer must not depend on:

- LangGraph or Google ADK.
- OpenAI, Anthropic, or Google SDKs.
- Database or ORM implementations.
- HTTP frameworks.
- Filesystem implementations.
- MCP or A2A transport implementations.

Infrastructure and integration layers implement the interfaces required by the domain and application layers.
