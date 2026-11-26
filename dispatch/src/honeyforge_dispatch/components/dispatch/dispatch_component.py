from typing import Protocol

from ._core.dispatch_contracts import (
    AssignmentObservation,
    AssignmentResult,
    AssignmentSubmission,
    DispatchOptions,
    ResultView,
    SubmissionOutcome,
)


class DispatchComponent(Protocol):
    def get_dispatch_options(self, cursor: str | None = None) -> DispatchOptions: ...

    def submit_assignment(
        self, submission: AssignmentSubmission
    ) -> SubmissionOutcome: ...

    def get_assignment(self, assignment_id: str) -> AssignmentObservation: ...

    def get_assignment_result(
        self,
        assignment_id: str,
        view: ResultView = "summary",
        cursor: str | None = None,
    ) -> AssignmentResult: ...
