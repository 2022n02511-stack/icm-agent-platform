"""Application contracts for checkpoint persistence."""

from typing import Protocol

from icm_platform.domain.checkpoints import Checkpoint
from icm_platform.domain.primitives import (
    CheckpointId,
    ExecutionAttemptId,
)


class CheckpointRepository(Protocol):
    """Persistence contract for immutable checkpoint metadata."""

    def get(self, checkpoint_id: CheckpointId) -> Checkpoint | None: ...

    def save(self, checkpoint: Checkpoint) -> None: ...

    def list_by_attempt(
        self,
        attempt_id: ExecutionAttemptId,
    ) -> list[Checkpoint]: ...
