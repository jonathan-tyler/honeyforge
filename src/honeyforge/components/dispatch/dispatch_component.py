from typing import Protocol

from ._core.dispatch_contracts import (
    AssignmentEvent,
    AssignmentObservation,
    AssignmentResult,
    AssignmentSubmission,
    DispatchOptions,
    EventOutcome,
    ResultView,
    RetentionSummary,
    SubmissionOutcome,
)


class DispatchComponent(Protocol):
    def get_dispatch_options(self, cursor: str | None = None) -> DispatchOptions: ...

    def submit_assignment(self, submission: AssignmentSubmission) -> SubmissionOutcome: ...

    def get_assignment(self, assignment_id: str) -> AssignmentObservation: ...

    def handle_assignment_event(self, event: AssignmentEvent) -> EventOutcome: ...

    def expire_results(self) -> RetentionSummary: ...

    def get_assignment_result(
        self,
        assignment_id: str,
        view: ResultView = "summary",
        cursor: str | None = None,
    ) -> AssignmentResult: ...
