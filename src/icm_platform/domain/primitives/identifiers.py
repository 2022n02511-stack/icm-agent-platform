"""Strongly typed identifiers used throughout the domain."""

from typing import Annotated, NewType, TypeVar

from pydantic import StringConstraints

TIdentifier = TypeVar("TIdentifier", bound=str)

ValidatedIdentifier = Annotated[
    TIdentifier,
    StringConstraints(strip_whitespace=True, min_length=1),
]

AgentId = NewType("AgentId", str)
AgentRevisionId = NewType("AgentRevisionId", str)

TaskId = NewType("TaskId", str)
TaskRevisionId = NewType("TaskRevisionId", str)

WorkspaceId = NewType("WorkspaceId", str)
WorkspaceSnapshotId = NewType("WorkspaceSnapshotId", str)
HumanWorkspaceMembershipId = NewType("HumanWorkspaceMembershipId", str)

ExecutionId = NewType("ExecutionId", str)
ExecutionAttemptId = NewType("ExecutionAttemptId", str)
EventId = NewType("EventId", str)
CorrelationId = NewType("CorrelationId", str)
ArtifactId = NewType("ArtifactId", str)

RuntimeId = NewType("RuntimeId", str)
RuntimeRevisionId = NewType("RuntimeRevisionId", str)
ModelConfigSnapshotId = NewType("ModelConfigSnapshotId", str)
CheckpointId = NewType("CheckpointId", str)

ProviderId = NewType("ProviderId", str)

ToolId = NewType("ToolId", str)
ToolInvocationId = NewType("ToolInvocationId", str)
ApprovalRequestId = NewType("ApprovalRequestId", str)

PrincipalId = NewType("PrincipalId", str)
