from collections.abc import Iterator
from dataclasses import dataclass
from math import isfinite
from typing import Protocol

from .dispatch_contracts import (
    AssignmentId,
    AssignmentSubmission,
    CommitId,
    DispatchModel,
    TaskState,
)


class DispatchUnavailable(Exception):
    """A dependency could not establish an authoritative observation."""


class AssignmentNotFound(Exception):
    """The durable assignment store authoritatively has no such identity."""


@dataclass(frozen=True)
class AssignmentRecord:
    assignment_id: str
    submission: AssignmentSubmission
    issue_number: int | None = None
    dispatch_confirmed: bool = False
    source_repository: str | None = None
    dispatch_namespace: str | None = None


FileIdentity = tuple[int, int]


class WorkspaceReceipt(DispatchModel):
    token: AssignmentId
    root: FileIdentity
    attempt: FileIdentity
    worker: FileIdentity
    checkout: FileIdentity
    source: FileIdentity
    packet: FileIdentity


class Attempt(DispatchModel):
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


class AssignmentRecords(Protocol):
    def preserve(self, record: AssignmentRecord) -> None: ...

    def bind_issue(self, assignment_id: str, issue_number: int) -> None: ...

    def confirm_dispatch(self, assignment_id: str) -> None: ...

    def read(self, assignment_id: str) -> AssignmentRecord: ...

    def for_issue(self, issue_number: int) -> AssignmentRecord | None: ...

    def claim(self, attempt: Attempt) -> bool: ...

    def save_attempt(self, attempt: Attempt) -> None: ...

    def read_attempt(self, assignment_id: str) -> Attempt | None: ...

    def attempts(self, namespace: str) -> Iterator[tuple[AssignmentRecord, Attempt]]: ...
