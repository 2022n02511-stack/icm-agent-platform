# Runtime Contract v1

**Project:** ICM Agent Platform
**Status:** Proposed — awaiting architectural review
**Version:** 1.0
**Date:** 2026-12-23

## 1. Purpose

The runtime contract defines the standard interface between ICM Agent Platform and external agent execution frameworks.

Its purpose is to allow different runtimes to execute agents while preserving consistent platform-level execution management, event handling, error reporting, cancellation, and recovery.

The contract must remain independent of any particular framework or model provider.

## 2. Design Principles

1. Runtime integrations implement platform-owned interfaces.
2. Domain and application contracts contain no framework-specific objects.
3. Runtime sessions remain owned by their respective adapters.
4. Platform execution records remain authoritative.
5. Runtime capabilities must be explicitly declared.
6. Events are normalized before platform persistence.
7. The platform controls retries and recovery.
8. Runtime-native checkpoints remain runtime-owned.
9. Contract data is immutable, including nested data.
10. Runtime SDKs remain optional dependencies.

## 3. Contract Components

The five foundational types are:

- RuntimeCapabilities
- ExecutionRequest
- PreparedExecution
- ExecutionEvent
- RuntimeFailure

Supporting types include:

- ValidationResult
- CheckpointReference
- RuntimeVersion
- ExecutionContext
- `ValidationResult`: Contains the validation outcome and structured validation issues.
- `CheckpointReference`: Identifies an opaque runtime-owned checkpoint and its compatibility metadata.

These supporting types may be refined during implementation without changing the architectural boundaries.

## 4. RuntimeCapabilities

Describes the capabilities supported by a runtime adapter.

### Fields

| Field | Type | Description |
|---|---|---|
| runtime_id | string | Stable runtime identifier |
| adapter_version | string | Platform adapter version |
| runtime_version | optional string | Underlying framework version |
| streaming | boolean | Supports incremental events |
| cancellation | boolean | Supports execution cancellation |
| checkpointing | boolean | Supports checkpoint creation |
| recovery | boolean | Supports checkpoint-based recovery |
| human_approval | boolean | Supports execution interruption for human input |
| supported_features | frozenset of strings | Additional capabilities |

### Invariants

- Capability descriptions are immutable.
- Core capabilities use explicitly typed fields.
- Additional capabilities use extensible feature identifiers.
- Each adapter reports its own capabilities.
- The platform records an effective capability snapshot for each execution.
- General capabilities do not guarantee compatibility with every execution configuration.
- Recovery support does not guarantee that every checkpoint is resumable.

## 5. ExecutionRequest

Describes exactly what the platform requests a runtime to execute.

### Fields

| Field | Type | Description |
|---|---|---|
| execution_id | string | Unique execution attempt identifier |
| agent_id | string | Stable agent identity |
| agent_revision_id | string | Exact immutable agent revision |
| task_id | string | Stable task identity |
| task_revision_id | string | Exact immutable task revision |
| workspace_id | string | Workspace identity |
| workspace_snapshot_id | string | Exact workspace snapshot |
| runtime_id | string | Selected runtime |
| model_config_snapshot_id | string | Immutable model configuration reference |
| input | JSON object | Execution-specific input |
| configuration | JSON object | Runtime-independent execution configuration |

### Invariants

- Resource references must resolve to valid records.
- Agent and task revisions cannot change after execution creation.
- Workspace snapshots must identify exact execution input state.
- Model configuration must reference an immutable snapshot.
- Runtime and model provider are separate dimensions.
- Credentials must not be embedded in the request.
- Full agent definitions and workspace contents are resolved separately.
- Configuration must not expose framework-specific objects.

### ValidationResult

- `valid`: Boolean indicating whether the execution request is valid.
- `issues`: Immutable collection of structured validation issues.

### CheckpointReference

- `checkpoint_id`: Opaque checkpoint identifier.
- `execution_id`: Original execution identifier.
- `runtime_id`: Runtime that created the checkpoint.
- `compatibility_metadata`: Runtime and adapter compatibility information.

Checkpoint references must not expose runtime-native checkpoint contents.

## 6. PreparedExecution

Represents a runtime session successfully prepared for execution.

### Fields

| Field | Type | Description |
|---|---|---|
| prepared_execution_id | string | Opaque prepared-session identifier |
| execution_id | string | Associated platform execution |
| runtime_id | string | Runtime responsible for the session |
| metadata | JSON object | Non-sensitive session metadata |

### Invariants

- The adapter owns the underlying runtime session.
- The platform receives only an opaque handle.
- Runtime-specific objects never appear in the public contract.
- Cancellation and cleanup operate through the prepared handle.
- The handle is temporary.
- It is not a checkpoint or recovery mechanism.
- Metadata must not contain credentials or sensitive runtime state.

## 7. ExecutionEvent

Represents an event emitted during execution.

### Fields

| Field | Type | Description |
|---|---|---|
| event_id | string | Unique event identity |
| execution_id | string | Associated execution |
| sequence | optional integer | Assigned by platform persistence |
| event_type | string | Normalized event identifier |
| timestamp | datetime | Event creation time |
| source | string | Event producer |
| payload | JSON object | Structured event data |
| metadata | JSON object | Optional runtime-specific information |

### Initial event vocabulary

- execution.created
- execution.started
- execution.completed
- execution.failed
- execution.cancelled
- execution.interrupted
- agent.started
- agent.completed
- message.delta
- tool.called
- tool.completed
- tool.failed
- artifact.created
- artifact.published
- checkpoint.created
- permission.requested
- permission.denied
- approval.required

### Invariants

- Event data is immutable.
- Payloads must be JSON-compatible.
- Runtime-specific information belongs in metadata.
- Sensitive values must be redacted before persistence.
- The platform assigns authoritative sequence numbers.
- Sequence numbers increase monotonically within an execution.
- Persisted events are append-only.
- Duplicate delivery must not create duplicate canonical events.
- Extensions may use namespaced event identifiers, such as `langgraph.node_started`.

## 8. RuntimeFailure

Represents a normalized runtime failure.

The platform type should be named RuntimeFailure rather than RuntimeError to avoid confusion with Python's built-in RuntimeError exception.

### Fields

| Field | Type | Description |
|---|---|---|
| code | string | Standardized error category |
| message | string | Human-readable explanation |
| retryable | boolean | Advisory retryability indicator |
| execution_id | optional string | Associated execution |
| runtime_id | string | Runtime reporting the failure |
| details | JSON object | Structured diagnostic information |

### Standard error categories

- VALIDATION_ERROR
- CONFIGURATION_ERROR
- AUTHENTICATION_ERROR
- RATE_LIMIT
- TIMEOUT
- RUNTIME_ERROR
- CANCELLED
- CHECKPOINT_ERROR
- RESOURCE_ERROR

### Invariants

- Adapters translate native exceptions into platform failures.
- Original diagnostic information is retained where safe.
- Sensitive values must be redacted.
- Retryability is advisory.
- The platform owns retry decisions.
- Extensions may use namespaced error identifiers.

## 9. RuntimeAdapter Interface

Each runtime integration implements a common asynchronous contract.

Conceptual interface:

    class RuntimeAdapter(Protocol):

        async def capabilities(self) -> RuntimeCapabilities:
            ...

        async def validate(
            self,
            request: ExecutionRequest,
        ) -> ValidationResult:
            ...

        async def prepare(
            self,
            request: ExecutionRequest,
        ) -> PreparedExecution:
            ...

        def execute(
            self,
            prepared: PreparedExecution,
        ) -> AsyncIterator[ExecutionEvent]:
            ...

        async def cancel(
            self,
            prepared: PreparedExecution,
        ) -> None:
            ...

        async def cleanup(
            self,
            prepared: PreparedExecution,
        ) -> None:
            ...

The exact method signatures may be refined during implementation, but the responsibilities and ownership boundaries are mandatory.

## 10. Lifecycle Semantics

The canonical lifecycle is:

1. Platform creates an execution.
2. Platform discovers runtime capabilities.
3. Adapter validates the execution request.
4. Adapter prepares its runtime session.
5. Platform records the running state.
6. Adapter executes and emits normalized events.
7. Platform persists events and updates execution state.
8. Platform determines the final outcome.strea
9. Adapter receives a cleanup attempt.

If preparation fails after allocating runtime resources, the adapter is
responsible for cleaning up those partially allocated resources before
returning the failure. The platform cannot rely on receiving a
PreparedExecution handle in this situation.

A successfully prepared session must receive a cleanup attempt, including after failure or cancellation.

Cleanup failure must be recorded separately and must not overwrite the original execution outcome.

Cleanup must not delete checkpoints needed for recovery.

## 11. Streaming and Event Persistence

Adapters emit events through an asynchronous iterator.

The platform is responsible for:

- Assigning authoritative sequence numbers.
- Persisting canonical events.
- Preserving event ordering.
- Deduplicating repeated event delivery.
- Redacting sensitive information.
- Maintaining append-only event history.

Additional event guarantees:

- Event producers must generate stable event IDs and preserve them across
  redelivery.
- Event IDs must be unique within an execution.
- The platform assigns sequence numbers transactionally during persistence.
- Repeated event IDs within an execution must not create duplicate canonical
  events.
- Concurrent events receive a deterministic persisted order, which may differ
  from their original production-time order.
- Sequence numbers must never be reused within an execution.

### Terminal Events

Every execution event stream must terminate with exactly one terminal event.

Supported terminal event types are:

- `execution.completed`
- `execution.failed`
- `execution.cancelled`
- `execution.interrupted`

The adapter must emit the terminal event corresponding to the runtime outcome.

Normal exhaustion of the event stream without a terminal event is an adapter contract violation and must not be interpreted as successful completion.

The platform validates terminal events and remains authoritative for
persisting the final execution status.

Cleanup must be attempted regardless of the terminal outcome.

The contract does not require every runtime to support every event type.

## 12. Cancellation

Cancellation is initiated by the platform and handled by the adapter.

Rules:

- Cancellation may be requested more than once.
- Cancellation requests do not imply successful termination.
- The platform confirms the execution outcome before marking it cancelled.
- Cleanup remains mandatory after cancellation.
- Cancellation failures must be reported explicitly.

## 13. Checkpointing and Recovery

Checkpoint contents remain owned by their originating runtime.

The platform stores opaque references and metadata.

Recovery requires:

- Runtime recovery capability.
- A valid checkpoint reference.
- Runtime and adapter compatibility.
- Compatible agent, task, workspace, and model configuration snapshots.
- Explicit platform authorization.

An interrupted execution is never rewritten.

Recovery creates a new execution attempt with a new execution ID, linked to
the original interrupted execution.

The new attempt must preserve the original:

- Agent revision.
- Task revision.
- Workspace snapshot.
- Model configuration snapshot.

The checkpoint must be compatible with the selected runtime, adapter version,
and relevant runtime configuration.

Recovery failure does not modify the original interrupted execution.

If recovery is unsupported or invalid, the platform must create a new
execution without claiming to have resumed the original.

## 14. Error and Retry Ownership

Adapters translate runtime-specific exceptions into RuntimeFailure.

The platform execution manager owns retry decisions.

Retry decisions consider:

- Error category.
- Retry policy.
- Remaining attempt limits.
- Idempotency.
- Runtime capabilities.
- Provider constraints.

Adapters must never silently create additional platform execution attempts.

## 15. Dependency and Isolation Boundaries

The platform core must remain independently installable.

Runtime SDKs are optional dependencies.

Each runtime integration:

- Implements the platform adapter contract.
- Encapsulates its framework-specific imports.
- Translates framework-specific events and errors.
- Owns its runtime session.
- Reports its capabilities and compatibility requirements.

Domain and application layers must not import external runtime SDKs.

## 16. Acceptance Criteria

A runtime integration conforms to Runtime Contract v1 when:

1. It implements the adapter interface.
2. It reports its capabilities.
3. It validates execution requests.
4. It prepares and owns runtime sessions.
5. It emits normalized events.
6. It supports cancellation according to its declared capabilities.
7. It provides cleanup behavior.
8. It translates native failures into RuntimeFailure.
9. It exposes checkpoint references when supported.
10. It does not bypass platform lifecycle or security policy.
11. It does not introduce mandatory runtime SDK dependencies into the core.
12. It passes the shared runtime adapter contract test suite.

## 17. Future Extensions

The contract may later accommodate:

- Runtime health checks.
- Resource usage reporting.
- Runtime session inspection.
- Advanced checkpoint compatibility.
- Streaming backpressure.
- Distributed execution.
- Runtime-specific observability extensions.

These extensions must preserve the platform's runtime-independent domain and application contracts.
