from dataclasses import dataclass
from typing import Protocol

from .dispatch_contracts import AssignmentSubmission, DispatchModel, TaskState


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


class Attempt(DispatchModel):
    assignment_id: str
    issue_number: int
    repository: str
    state: TaskState = "unknown"
    started_at: float | None = None
    stopped_at: float | None = None
    source_local: bool = False
    packet_local: bool = False
    source_head: str | None = None
    packet_digest: str | None = None
    collected: bool = False


class AssignmentRecords(Protocol):
    def preserve(self, record: AssignmentRecord) -> None: ...

    def bind_issue(self, assignment_id: str, issue_number: int) -> None: ...

    def confirm_dispatch(self, assignment_id: str) -> None: ...

    def read(self, assignment_id: str) -> AssignmentRecord: ...

    def for_issue(self, issue_number: int) -> AssignmentRecord | None: ...

    def claim(self, attempt: Attempt) -> bool: ...

    def save_attempt(self, attempt: Attempt) -> None: ...

    def read_attempt(self, assignment_id: str) -> Attempt | None: ...
