from math import isfinite
from typing import Protocol

from .execution_contracts import AssignmentId, CommitId, ExecutionModel, ExecutionTarget, TaskState


class ExecutionUnavailable(Exception):
    """A dependency could not establish an authoritative execution observation."""


FileIdentity = tuple[int, int]


class WorkspaceReceipt(ExecutionModel):
    token: AssignmentId
    root: FileIdentity
    attempt: FileIdentity
    worker: FileIdentity
    checkout: FileIdentity
    source: FileIdentity
    packet: FileIdentity


class Attempt(ExecutionModel):
    assignment_id: AssignmentId
    issue_number: int
    repository: str
    state: TaskState = "unknown"
    started_at: float | None = None
    stopped_at: float | None = None
    source_local: bool = False
    packet_local: bool = False
    source_head: CommitId | None = None
    packet_digest: str | None = None
    packet_file_count: int | None = None
    source_published: bool = False
    packet_published: bool = False
    collected: bool = False
    publication_finished: bool | None = None
    workspace: WorkspaceReceipt | None = None
    packet_archive: FileIdentity | None = None
    local_source_expired: bool = False
    local_packet_expired: bool = False
    published_packet_expired: bool = False

    def matches_target(self, target: ExecutionTarget) -> bool:
        return (
            self.assignment_id == target.assignment_id
            and self.issue_number == target.issue_number
            and self.repository == target.repository
        )

    @property
    def confirmed_stop(self) -> float | None:
        start, stop = self.started_at, self.stopped_at

        if (
            self.state in ("finished", "failed")
            and start is not None
            and stop is not None
            and isfinite(start)
            and isfinite(stop)
            and 0 <= start <= stop
        ):
            return stop

        return None


class AttemptRecords(Protocol):
    def claim(self, attempt: Attempt) -> bool: ...

    def save_attempt(self, attempt: Attempt) -> None: ...

    def read_attempt(self, assignment_id: str) -> Attempt | None: ...

    def claims(self) -> tuple[tuple[str, int], ...]: ...
