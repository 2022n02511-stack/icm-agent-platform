"""Strongly typed identifiers used throughout the domain."""

from typing import Annotated, NewType

from pydantic import StringConstraints

Identifier = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
]

AgentId = NewType("AgentId", Identifier)
AgentRevisionId = NewType("AgentRevisionId", Identifier)

TaskId = NewType("TaskId", Identifier)
TaskRevisionId = NewType("TaskRevisionId", Identifier)

WorkspaceId = NewType("WorkspaceId", Identifier)
WorkspaceSnapshotId = NewType("WorkspaceSnapshotId", Identifier)

ExecutionId = NewType("ExecutionId", Identifier)
ExecutionAttemptId = NewType("ExecutionAttemptId", Identifier)
EventId = NewType("EventId", Identifier)
CorrelationId = NewType("CorrelationId", Identifier)
ArtifactId = NewType("ArtifactId", Identifier)

RuntimeId = NewType("RuntimeId", Identifier)
RuntimeRevisionId = NewType("RuntimeRevisionId", Identifier)
ModelConfigSnapshotId = NewType("ModelConfigSnapshotId", Identifier)
CheckpointId = NewType("CheckpointId", Identifier)

ProviderId = NewType("ProviderId", Identifier)
