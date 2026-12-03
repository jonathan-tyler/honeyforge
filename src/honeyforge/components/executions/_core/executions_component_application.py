from collections.abc import Callable

from .attempt_records import AttemptRecords, ExecutionUnavailable
from .execute import AssignmentSupervisor
from .execution_contracts import (
    AssignmentEvent,
    EventOutcome,
    ExecutionReadback,
    ExecutionTarget,
    ExecutionWork,
    ResultView,
    RetentionSummary,
)
from .result_readback import ResultReadback
from .retention import AssignmentRetention


class ExecutionsComponentApplication:
    def __init__(
        self,
        records: AttemptRecords,
        readback: ResultReadback,
        execution: AssignmentSupervisor | None,
        retention: AssignmentRetention | None,
    ) -> None:
        self._records = records
        self._readback = readback
        self._execution = execution
        self._retention = retention

    def handle_assignment_event(
        self, event: AssignmentEvent, lookup: Callable[[int], ExecutionWork | None]
    ) -> EventOutcome:
        if self._execution is None:
            raise ExecutionUnavailable("Assignment execution is not configured")

        return self._execution.handle(event, lookup)

    def inspect(
        self,
        assignment_id: str,
        target: ExecutionTarget | None,
        view: ResultView,
        cursor: str | None,
    ) -> ExecutionReadback | None:
        attempt = self._records.read_attempt(assignment_id)

        if attempt is None:
            return None

        if (
            target is None
            or target.assignment_id != assignment_id
            or not attempt.matches_target(target)
        ):
            raise ExecutionUnavailable("Assignment attempt binding could not be verified")

        return self._readback.result(target, attempt, view, cursor)

    def expire_results(
        self, lookup: Callable[[str, int], ExecutionTarget | None]
    ) -> RetentionSummary:
        if self._retention is None:
            raise ExecutionUnavailable("Trusted Dispatch maintenance is not configured")

        return self._retention.expire(lookup)
