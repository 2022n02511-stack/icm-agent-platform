# ICM Agent Platform

**A runtime-independent platform for defining, executing, orchestrating, and managing AI agents across frameworks and model providers.**

ICM Agent Platform aims to provide a consistent infrastructure layer for building and operating AI agents without locking developers into a single framework, runtime, or model provider.

Define an agent's working environment once. Execute it through different supported runtimes while maintaining consistent execution management, workspace handling, security, and observability.

> **Project status:** Early development. Architecture and foundational contracts are being established. Runtime integrations and execution capabilities are not yet generally available.

## Why ICM Agent Platform?

The agent ecosystem is growing rapidly, with frameworks such as LangGraph, Google ADK, OpenAI Agents SDK, and Claude Agent SDK offering different approaches to agent execution.

However, applications built around these frameworks often develop framework-specific execution management, persistence, security, and orchestration layers.

ICM Agent Platform aims to provide a common platform layer across these systems.

## Core Vision

- **Runtime independence:** Integrate multiple agent execution frameworks through a common adapter contract.
- **ICM workspace integration:** Use structured workspaces to organize agent instructions, context, resources, and working environments.
- **Execution management:** Provide consistent lifecycle management, execution tracking, cancellation, and recovery.
- **Multi-agent orchestration:** Coordinate multiple agents, tasks, and workflows.
- **Centralized security:** Manage tool permissions, authorization, and execution policies at the platform level.
- **Observability:** Maintain structured execution events, artifacts, and execution history.
- **Model independence:** Separate model providers from execution runtimes.

## Architecture

ICM Agent Platform follows a modular monolith architecture initially.

```text
                 Developer / User
                       |
                 CLI / Python API
                       |
               Platform Application
                       |
       +---------------+----------------+
       |               |                |
  Agent Registry  Execution Manager  Orchestrator
       |               |                |
       +---------------+----------------+
                       |
                 Platform Core
                       |
       +---------------+----------------+
       |               |                |
  Workspace       Policy & Tool     Event & Artifact
  Resolver         Gateway           Management
                       |
                 Runtime Adapters
                       |
       +---------------+----------------+
       |               |                |
    LangGraph      Google ADK      OpenAI Agents
                       |
                 Claude Agent SDK
                       |
                Model Providers
```

The platform owns execution management and platform-level policies. Runtime adapters encapsulate framework-specific execution behavior.

## Runtime Integration Strategy

The platform is designed to integrate with existing frameworks rather than recreate their execution engines.

Planned integration targets include:

| Runtime / Framework | Integration |
|---|---|
| LangGraph | Planned |
| Google ADK | Planned |
| OpenAI Agents SDK | Planned |
| Claude Agent SDK | Planned |

Runtime integrations will be optional dependencies. Installing the core platform should not require every supported runtime SDK.

Model providers remain a separate architectural concern from execution runtimes.

## Core Domain Concepts

The platform's domain model distinguishes:

- **Agent:** A stable identity with immutable configuration revisions.
- **Task:** A defined unit of work with immutable revisions.
- **Workspace:** A shared working environment that executions access through controlled snapshots and isolation.
- **Runtime:** An execution engine implementing the platform's runtime contract.
- **Model Provider:** The provider supplying model capabilities.
- **Execution:** A specific attempt to execute an agent against a task.
- **Event:** An immutable record of execution activity.
- **Artifact:** An output produced by an execution, with provenance.

This separation allows agents, tasks, workspaces, runtimes, and model providers to evolve independently.

## Runtime Contract

The platform is establishing a runtime-independent adapter contract.

The proposed contract defines:

- Runtime capability discovery.
- Execution request validation.
- Runtime session preparation.
- Asynchronous event streaming.
- Cancellation and cleanup.
- Standardized runtime failures.
- Checkpoint references and recovery semantics.

See [Runtime Contract v1](docs/architecture/runtime-contract-v1.md).

## Technology Stack

| Area | Technology |
|---|---|
| Language | Python |
| Package management | uv |
| Data validation | Pydantic |
| Persistence | SQLite initially, PostgreSQL later |
| Testing | pytest |
| Code quality | Ruff, mypy |
| Future CLI | Typer, Rich |
| Future HTTP API | FastAPI |
| Future integrations | MCP, A2A |

Technology choices may evolve as implementation progresses.

## Documentation

Architecture and design decisions are documented separately from implementation.

### Architecture

- [Architecture v1](docs/architecture/architecture-v1.md)
- [Domain Model](docs/architecture/domain-model.md)
- [Runtime Contract v1](docs/architecture/runtime-contract-v1.md)

### Architecture Decision Records

- [ADR-001: Domain Identity and Revisions](docs/decisions/ADR-001-domain-identity-and-revisions.md)
- [ADR-002: Workspace Isolation](docs/decisions/ADR-002-workspace-isolation.md)
- [ADR-003: Runtime Independence](docs/decisions/ADR-003-runtime-independence.md)
- [ADR-004: Runtime Adapter Contract](docs/decisions/ADR-004-runtime-adapter-contract.md)

## Development

### Requirements

- Python 3.11+
- [uv](https://docs.astral.sh/uv/)

### Setup

```bash
git clone https://github.com/2022n02511-stack/icm-agent-platform.git
cd icm-agent-platform

uv sync --dev
```

### Run Tests

```bash
uv run pytest
```

### Code Quality

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy src
```

## Project Roadmap

The initial development direction is:

1. Establish the domain model and immutable contracts.
2. Implement the runtime adapter interface and contract tests.
3. Build workspace discovery and context resolution.
4. Implement execution lifecycle management and persistence.
5. Integrate the first external agent runtime.
6. Add centralized tool authorization and security enforcement.
7. Introduce multi-agent orchestration.
8. Expand runtime integrations and observability.

## Design Philosophy

- Integrate existing agent infrastructure instead of unnecessarily rebuilding it.
- Keep the platform independent of individual runtime frameworks.
- Keep domain contracts independent of external SDKs.
- Treat security and authorization as platform responsibilities.
- Preserve execution history and artifact provenance.
- Make integrations modular and optional.

## License

This project is licensed under the [Apache License 2.0](LICENSE).

---

**ICM Agent Platform** — A common platform for managing agents across runtimes.