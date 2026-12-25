"""SQLAlchemy Core persistence tables."""

from icm_platform.infrastructure.persistence.tables.agents import (
    agent_revisions,
    agents,
)
from icm_platform.infrastructure.persistence.tables.events import execution_events
from icm_platform.infrastructure.persistence.tables.executions import (
    execution_attempts,
    executions,
)
from icm_platform.infrastructure.persistence.tables.tasks import (
    task_revisions,
    tasks,
)

__all__ = [
    "agent_revisions",
    "agents",
    "execution_attempts",
    "execution_events",
    "executions",
    "task_revisions",
    "tasks",
]
