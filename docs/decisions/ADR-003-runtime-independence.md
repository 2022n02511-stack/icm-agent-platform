# ADR-003: Runtime Independence and Adapter Strategy

- Status: Accepted
- Date: 2026-12-23

## Context

Agent execution frameworks provide different capabilities, APIs, execution models, state management, and model integrations.

Building the platform around one framework would create unnecessary coupling and limit future integrations.

Reimplementing existing agent runtimes would duplicate substantial functionality and increase maintenance costs.

## Decision

The platform remains runtime-independent.

Existing frameworks and agent runtimes are integrated through platform-owned runtime adapter contracts.

Initial integration priority:

1. LangGraph.
2. Google ADK.
3. OpenAI Agents SDK.
4. Claude Agent SDK.

Runtime selection and model-provider selection are independent dimensions.

Adapters translate between platform execution contracts and runtime-specific interfaces.

Runtime-specific state and checkpoints remain owned by their respective runtimes. The platform stores references and metadata rather than requiring a universal checkpoint representation.

Runtime capabilities must be discoverable. The platform must not assume that every adapter supports streaming, cancellation, checkpointing, or recovery.

Runtime SDKs are optional dependencies. Installing the platform core must not require installing every supported runtime.

## Consequences

- The platform core remains independent of framework APIs.
- New runtimes can be integrated without redesigning the domain model.
- Each adapter must implement and test the platform contract.
- Capability differences must be represented explicitly.
- Runtime-specific behavior may require adapter-specific configuration.
- Cross-runtime portability is limited by actual capability differences.

## Alternatives Considered

### Build a Proprietary Agent Runtime

Rejected because it would duplicate existing framework functionality and create a large maintenance burden.

### Depend Directly on One Framework

Rejected because it would couple platform domain and execution management to one runtime.

### Normalize Every Runtime Capability Into a Universal Feature Set

Rejected because it would hide meaningful differences and encourage unsupported capability assumptions.