"""SQLAlchemy Core persistence tables."""

from icm_platform.infrastructure.persistence.tables.agents import (
    agent_revisions,
    agents,
)
from icm_platform.infrastructure.persistence.tables.artifacts import artifacts
from icm_platform.infrastructure.persistence.tables.checkpoints import (
    checkpoints,
)
from icm_platform.infrastructure.persistence.tables.events import execution_events
from icm_platform.infrastructure.persistence.tables.executions import (
    execution_attempts,
    executions,
)
from icm_platform.infrastructure.persistence.tables.identities import (
    external_identities,
    principals,
)
from icm_platform.infrastructure.persistence.tables.model_configs import (
    model_config_snapshots,
    model_providers,
)
from icm_platform.infrastructure.persistence.tables.runtimes import (
    runtime_revisions,
    runtimes,
)
from icm_platform.infrastructure.persistence.tables.tasks import (
    task_revisions,
    tasks,
)
from icm_platform.infrastructure.persistence.tables.tool_approval_requests import (
    tool_approval_requests,
)
from icm_platform.infrastructure.persistence.tables.tool_invocation_snapshots import (
    tool_invocation_snapshots,
)
from icm_platform.infrastructure.persistence.tables.tools import tools
from icm_platform.infrastructure.persistence.tables.workspaces import (
    human_workspace_memberships,
    workspace_snapshot_files,
    workspace_snapshots,
    workspaces,
)

from .tool_invocation_reconciliations import tool_invocation_reconciliations
from .tool_invocation_reservations import tool_invocation_reservations

__all__ = [
    "agent_revisions",
    "agents",
    "checkpoints",
    "execution_attempts",
    "execution_events",
    "executions",
    "task_revisions",
    "tasks",
    "human_workspace_memberships",
    "workspace_snapshot_files",
    "workspace_snapshots",
    "workspaces",
    "artifacts",
    "runtime_revisions",
    "runtimes",
    "model_providers",
    "model_config_snapshots",
    "tools",
    "tool_invocation_reservations",
    "tool_invocation_reconciliations",
    "tool_approval_requests",
    "tool_invocation_snapshots",
    "external_identities",
    "principals",
]
