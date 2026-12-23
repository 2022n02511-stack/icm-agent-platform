# ADR-004: Runtime Adapter Contract

- Status: Accepted
- Date: 2026-12-23

## Context

ICM Agent Platform must support multiple agent execution frameworks without
coupling its domain or application layers to any specific runtime.

Different runtimes expose different execution lifecycles, streaming mechanisms,
checkpoint systems, cancellation behavior, and capabilities.

The platform therefore requires a stable integration contract.

## Decision

The platform will define a runtime-independent asynchronous adapter contract.

Each supported runtime will implement this contract through an independent
adapter.

### Adapter responsibilities

1. Capability discovery.
2. Execution request validation.
3. Runtime preparation.
4. Execution and normalized event streaming.
5. Execution cancellation.
6. Runtime resource cleanup.
7. Translation of native errors into platform errors.
8. Exposure of opaque checkpoint references where supported.

### Contract

The conceptual interface is:

    class RuntimeAdapter(Protocol):
        async def capabilities(self) -> RuntimeCapabilities: ...

        async def validate(
            self,
            request: ExecutionRequest,
        ) -> ValidationResult: ...

        async def prepare(
            self,
            request: ExecutionRequest,
        ) -> PreparedExecution: ...

        def execute(
            self,
            prepared: PreparedExecution,
        ) -> AsyncIterator[ExecutionEvent]: ...

        async def cancel(
            self,
            prepared: PreparedExecution,
        ) -> None: ...

        async def cleanup(
            self,
            prepared: PreparedExecution,
        ) -> None: ...

The concrete contract types will be defined independently of runtime SDKs.

### Lifecycle ownership

The platform execution manager owns the canonical execution lifecycle,
status transitions, persistence, and recovery decisions.

Runtime adapters own framework-specific preparation, execution, cancellation,
and resource management.

### Capability discovery

Adapters must explicitly report supported capabilities, including where
applicable:

- Streaming
- Cancellation
- Checkpointing
- Recovery
- Tool integration
- Human approval or interruption

The platform must not assume unsupported capabilities.

### Event normalization

Adapters translate native runtime events into normalized platform events.

The platform persists canonical events and preserves relevant runtime-specific
metadata without making it part of the mandatory contract.

### Error handling

Adapters translate native exceptions into structured platform errors.

The original diagnostic information should be retained where safe, with
sensitive information redacted.

The platform owns retry decisions. Adapters must not silently create additional
platform execution attempts.

### Cancellation and cleanup

Cancellation requests do not imply that execution has stopped.

The platform records cancellation only after the outcome is confirmed.

Every successfully prepared runtime session must receive a cleanup attempt.

Cleanup failures must be recorded separately and must not hide the original
execution failure.

Cleanup must preserve checkpoints needed for recovery.

### Checkpoint ownership and recovery

Runtime-native checkpoint contents remain owned by their respective runtimes.

The platform stores opaque checkpoint references and associated metadata.

An interrupted execution remains immutable in execution history.

Recovery requires explicit platform authorization, runtime support, a valid
checkpoint, and compatible execution configuration.

Recovery creates a new execution attempt linked to the interrupted execution.
It does not rewrite the original execution.

The new attempt must preserve the original agent revision, task revision,
workspace snapshot, and applicable runtime compatibility requirements.

If recovery is unsupported or impossible, the platform must start a new
execution rather than claim to have resumed the original one.

### Dependency boundaries

Runtime SDKs are optional integrations.

The core platform must not require users to install every supported runtime.

Domain and application layers must not import runtime-specific SDKs.

Only the corresponding adapter may depend on its framework SDK.

## Consequences

- Runtime integrations can evolve independently.
- The platform maintains consistent execution records across frameworks.
- Runtime-specific behavior remains encapsulated.
- Users install only the integrations they need.
- Some runtime capabilities will differ and must be exposed explicitly.
- Recovery behavior depends on runtime support and compatibility.

## Alternatives considered

### Runtime-specific execution management

Rejected because it would couple the platform's execution lifecycle to
individual frameworks.

### Mandatory installation of every runtime SDK

Rejected because it increases installation size, dependency conflicts,
and unnecessary coupling.

### Platform-owned checkpoint formats

Rejected because framework-native state is runtime-specific and may not be
portable between frameworks.