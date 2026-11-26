from dataclasses import dataclass
from typing import Protocol

from .dispatch_contracts import AssignmentSubmission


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


class AssignmentRecords(Protocol):
    def preserve(self, record: AssignmentRecord) -> None: ...

    def bind_issue(self, assignment_id: str, issue_number: int) -> None: ...

    def confirm_dispatch(self, assignment_id: str) -> None: ...

    def read(self, assignment_id: str) -> AssignmentRecord: ...
