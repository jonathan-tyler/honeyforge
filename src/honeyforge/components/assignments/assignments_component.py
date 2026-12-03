from typing import Protocol

from ..executions import ExecutionTarget, ExecutionWork
from ._core.assignment_contracts import (
    AssignmentObservation,
    AssignmentResult,
    AssignmentSubmission,
    DispatchOptions,
    ResultView,
    SubmissionOutcome,
)


class AssignmentsComponent(Protocol):
    def get_dispatch_options(self, cursor: str | None = None) -> DispatchOptions: ...

    def submit_assignment(self, submission: AssignmentSubmission) -> SubmissionOutcome: ...

    def get_assignment(self, assignment_id: str) -> AssignmentObservation: ...

    def get_assignment_result(
        self,
        assignment_id: str,
        view: ResultView = "summary",
        cursor: str | None = None,
    ) -> AssignmentResult: ...

    def requested_work(self, issue_number: int) -> ExecutionWork | None:
        """Resolve fixed work only for a bound issue with an observed dispatch request."""
        ...

    def claimed_target(self, assignment_id: str, issue_number: int) -> ExecutionTarget | None:
        """Resolve a durable claim's original target without consulting current issue labels."""
        ...
