# ICM Agent Platform — Architecture v1

## 1. Product Definition

The ICM Agent Platform is a runtime-independent platform for defining, executing, managing, and orchestrating agents built around ICM workspaces.

Its central proposition is to define an agent working environment once, then execute it through supported runtimes and model providers while preserving consistent management, state, security, and observability.

ICM organizes the working environment. A runtime executes the agent. The platform manages the relationship between them.

## 2. Architectural Principles

1. ICM remains independent and platform-agnostic.
2. Existing agent frameworks and runtimes are integrated rather than reimplemented.
3. Runtime-specific behavior is isolated behind adapters.
4. Model providers are independent of runtime selection.
5. Platform domain contracts remain framework-independent.
6. Execution records and events are consistent across runtimes.
7. Security policy is centrally enforced.
8. Runtime-native state remains owned by its runtime.
9. The initial product is a modular monolith.
10. Integrations are optional dependencies rather than mandatory core dependencies.

## 3. High-Level Architecture

```text
Developer / User
       |
       v
CLI / Python API / Future HTTP API
       |
       v
Platform Application Layer
       |
       +----------------------------------+
       |           Platform Core          |
       |                                  |
       |  Agent Registry                  |
       |  Workspace Loader                |
       |  Context Resolver                |
       |  Task Registry                   |
       |  Execution Manager               |
       |  Orchestration Engine            |
       |  Policy Engine                   |
       |  Tool Gateway                    |
       |  Artifact Manager                |
       |  Event and Audit Manager         |
       +----------------------------------+
                       |
                       v
       +----------------------------------+
       |         Integration Layer        |
       |                                  |
       |  Runtime Adapter Registry        |
       |  LangGraph Adapter               |
       |  Google ADK Adapter              |
       |  OpenAI Agents SDK Adapter       |
       |  Claude Agent SDK Adapter        |
       |  Optional MCP / A2A Integrations |
       +----------------------------------+
                       |
                       v
       External Runtimes and Providers
                       |
                       v
       +----------------------------------+
       |          Infrastructure          |
       |                                  |
       |  SQLite / PostgreSQL             |
       |  Workspace and Artifact Storage  |
       |  Runtime-owned Checkpoint Storage|
       |  Logging and Telemetry           |
       +----------------------------------+
```

## 4. Architectural Layers

### Domain Layer

Contains platform-owned concepts and rules:

- Agents and agent revisions.
- Tasks and task revisions.
- Workspaces and workspace snapshots.
- Executions and execution statuses.
- Events, artifacts, and checkpoints.
- Workflow definitions and workflow runs.

The domain layer contains no framework-specific or infrastructure-specific code.

### Application Layer

Coordinates platform use cases:

- Register and inspect agents.
- Discover and load workspaces.
- Register and resolve task revisions.
- Validate execution requests.
- Select compatible runtimes.
- Start, monitor, cancel, and recover executions.
- Coordinate multi-agent workflows.
- Publish and retrieve artifacts.

The application layer coordinates domain objects through interfaces.

### Integration Layer

Connects external systems to platform contracts:

- Runtime adapters.
- Model-provider integrations where necessary.
- MCP client and server integrations.
- A2A communication integrations.

An integration translates between external APIs and platform-owned contracts. It does not redefine the platform domain.

### Infrastructure Layer

Implements technical capabilities:

- Database repositories.
- Workspace and artifact storage.
- Runtime process management.
- Checkpoint references.
- Logging and telemetry.
- Execution isolation.

Infrastructure can change without changing domain concepts.

## 5. Core Component Responsibilities

| Component | Responsibility | Must not own |
|---|---|---|
| Agent Registry | Agent identities and revisions | Runtime execution |
| Workspace Loader | ICM discovery and loading | Authorization |
| Context Resolver | Context selection and assembly | Tool permissions |
| Task Registry | Task identities and revisions | Agent execution |
| Runtime Registry | Runtime discovery and capabilities | Workflow policy |
| Execution Manager | Run lifecycle and normalized results | Model reasoning loop |
| Orchestration Engine | Dependencies and coordination | Individual runtime internals |
| Policy Engine | Authorization decisions | Agent instructions |
| Tool Gateway | Validated and authorized tool access | Unrestricted tool execution |
| Artifact Manager | Artifact metadata and provenance | Runtime checkpoint internals |
| Event Manager | Ordered execution events and audit records | Mutable execution history |
| Persistence Layer | Canonical platform records | Framework-specific state translation |

## 6. Runtime Independence

The platform does not implement its own agent reasoning loop.

It integrates existing runtimes through a common adapter contract.

Initial runtime priority:

1. LangGraph.
2. Google ADK.
3. OpenAI Agents SDK.
4. Claude Agent SDK.

This is an integration priority, not a restriction on future adapters.

A runtime adapter translates platform execution requests into runtime-specific operations and translates runtime activity into platform events and results.

Runtime capabilities must be discoverable. The platform must not assume every runtime supports streaming, cancellation, checkpointing, or recovery.

## 7. Runtime and Model Provider Separation

Runtime selection and model-provider selection are separate execution dimensions.

Examples:

- LangGraph with OpenAI.
- LangGraph with Anthropic.
- Google ADK with Gemini.
- Google ADK with another supported provider.
- OpenAI Agents SDK with an appropriate supported model.
- Claude Agent SDK with Anthropic models.

The platform records both selections independently.

Provider compatibility is determined by the selected runtime and its available integrations.
## 8. ICM Workspace Integration

The platform consumes existing ICM workspaces without requiring changes to the ICM methodology.

Workspace discovery should work without a platform-specific manifest.

An optional `agent.yaml` manifest may provide execution metadata:

- Preferred runtime.
- Model requirements.
- Tool declarations.
- Execution constraints.
- Agent registration hints.

The manifest is optional, not a mandatory ICM requirement.

Workspace instructions are context, not authorization policy.

## 9. Execution and Persistence

The platform stores canonical records for:

- Agents and their revisions.
- Tasks and their revisions.
- Workspace references and snapshots.
- Executions and statuses.
- Execution events.
- Artifact metadata and provenance.
- Checkpoint references.
- Workflow definitions and runs.

Runtime-native checkpoints remain runtime-owned. The platform stores references and metadata needed to associate them with executions.

Execution history and events are append-only.

Initial persistence target: SQLite.

Future persistence target: PostgreSQL.

## 10. Security Architecture

Security is enforced through platform-controlled boundaries.

The intended tool execution path is:

Agent / Runtime
    |
    v
Tool Gateway
    |
    v
Policy Engine
    |
    +---- Denied
    |
    +---- Approval Required
    |
    v
Restricted Tool Execution
    |
    v
Audit Event

Core rules:

- Workspace instructions cannot grant permissions.
- Runtime requests do not override platform policy.
- Tool access passes through the gateway when platform enforcement is required.
- Credentials are separated from workspace context.
- Sensitive values are redacted from logs and events.
- MCP integrations require explicit registration and trust.
- A2A delegation requires authenticated identity and scoped authorization.
- An allowlist alone is not a sandbox.

Initial execution isolation can use Docker or Podman where appropriate.
## 11. Multi-Agent Execution

Each execution receives its own execution identity and isolated working environment.

Agents may reference a shared workspace, but concurrent writes must be controlled.

Cross-agent collaboration occurs through explicit mechanisms:

- Artifact publication.
- Versioned artifact references.
- Controlled workspace updates.
- Version checks and conflict handling.

A workflow coordinates independent executions rather than collapsing all agents into one shared mutable execution.

## 12. Initial Technology Choices

| Area | Initial choice |
|---|---|
| Language | Python 3.11+ |
| Package management | uv |
| Domain models | Pydantic v2 where appropriate |
| Async execution | asyncio / AnyIO |
| Initial runtime | LangGraph |
| Second runtime | Google ADK |
| Persistence | SQLite |
| ORM | SQLAlchemy 2 |
| CLI | Typer and Rich |
| API | FastAPI, later |
| Testing | pytest |
| Linting and formatting | Ruff |
| Type checking | mypy |
| Telemetry | OpenTelemetry, later |
| Tool integration | MCP, optional |
| Agent-to-agent communication | A2A, later |

Runtime SDKs must be optional dependencies.

## 13. Initial Delivery Boundaries

The first implementation should establish:

1. Domain models and invariants.
2. ICM workspace discovery and loading.
3. Agent and task registration.
4. Runtime adapter contracts.
5. Execution lifecycle management.
6. Persistent execution records and events.
7. One working runtime integration.
8. Basic security and tool-access boundaries.

The first release does not require:

- Microservices.
- A web dashboard.
- A distributed scheduler.
- A complete workflow designer.
- Multiple runtime integrations at once.
- A custom model reasoning engine.
- Full A2A support.

These capabilities can be introduced when the core platform contracts are stable.
## 14. Python Package Structure

The platform will use a modular Python package organized around domain,
application, integration, and infrastructure boundaries.

Initial proposed structure:

    src/icm_platform/
    ├── __init__.py
    ├── domain/
    │   ├── agents/
    │   ├── tasks/
    │   ├── workspaces/
    │   ├── executions/
    │   ├── events/
    │   ├── artifacts/
    │   └── runtimes/
    │
    ├── application/
    │   ├── ports/
    │   │   └── runtime.py
    │   ├── execution_manager.py
    │   ├── runtime_registry.py
    │   ├── workspace_resolver.py
    │   └── recovery_manager.py
    │
    ├── integrations/
    │   └── runtimes/
    │       ├── langgraph/
    │       ├── google_adk/
    │       ├── openai_agents/
    │       └── claude_agent/
    │
    ├── infrastructure/
    │   ├── persistence/
    │   ├── storage/
    │   ├── events/
    │   └── configuration/
    │
    └── api/
        └── cli/

### Package responsibilities

- `domain`: Platform-owned entities, value objects, invariants, and domain rules.
- `application`: Use cases, execution coordination, runtime selection, and recovery.
- `application/ports`: Interfaces required by application services, including
  the runtime adapter protocol.
- `integrations`: Implementations of external runtime and provider integrations.
- `infrastructure`: Database repositories, storage implementations, and
  technical services.
- `api`: User-facing entry points such as the CLI and future HTTP API.

### Dependency rules

1. Domain must not depend on application, integrations, or infrastructure.
2. Application may depend on domain and its own declared interfaces.
3. Runtime integrations implement application interfaces.
4. Infrastructure implements persistence and other technical interfaces.
5. Runtime-specific SDK imports are restricted to their corresponding adapters.
6. Public platform contracts must not expose framework-specific objects.

The package structure may evolve as implementation requirements become clearer,
but these dependency boundaries must remain intact.

## 15. Dependency and Integration Strategy

The core platform must remain independently installable without any agent
framework SDK.

### Core dependencies

Core dependencies should be limited to capabilities needed by the platform
itself, such as domain validation, persistence, and configuration.

### Optional runtime dependencies

Runtime integrations will be installable independently through optional
package extras.

Proposed installation interface:

- `icm-platform[langgraph]`
- `icm-platform[google-adk]`
- `icm-platform[openai-agents]`
- `icm-platform[claude-agent]`

These extras install only the dependencies required by their respective
integrations.

### Dependency rules

- Runtime SDKs must never become mandatory core dependencies.
- Importing `icm_platform` must not require runtime SDKs.
- An unavailable optional integration must not prevent other integrations
  from working.
- Runtime adapters must declare their compatibility requirements.
- Runtime and model-provider dependencies must remain independently managed
  wherever the underlying frameworks permit it.
- Optional integrations must fail with actionable installation errors when
  their required SDK is unavailable.

### Installation philosophy

Users should be able to install the platform core, select the runtimes they
need, and add further integrations without changing the platform's domain
or application contracts.
