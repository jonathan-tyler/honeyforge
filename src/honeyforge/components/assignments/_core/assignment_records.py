from dataclasses import dataclass
from typing import Protocol

from .assignment_contracts import AssignmentSubmission


class AssignmentUnavailable(Exception):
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
    frozen_input: bytes | None = None
    input_confirmed: bool = False


class AssignmentRecords(Protocol):
    def preserve(self, record: AssignmentRecord) -> None: ...

    def bind_issue(self, assignment_id: str, issue_number: int, frozen_input: bytes) -> None: ...

    def confirm_input(self, assignment_id: str) -> None: ...

    def confirm_dispatch(self, assignment_id: str) -> None: ...

    def read(self, assignment_id: str) -> AssignmentRecord: ...

    def for_issue(self, issue_number: int) -> AssignmentRecord | None: ...

    def for_claim(
        self, assignment_id: str, issue_number: int, namespace: str
    ) -> AssignmentRecord | None: ...
