from collections.abc import Callable
from typing import Protocol

from ._core.execution_contracts import (
    AssignmentEvent,
    EventOutcome,
    ExecutionReadback,
    ExecutionTarget,
    ExecutionWork,
    ResultView,
    RetentionSummary,
)


class ExecutionsComponent(Protocol):
    def handle_assignment_event(
        self, event: AssignmentEvent, lookup: Callable[[int], ExecutionWork | None]
    ) -> EventOutcome:
        """Authorize the event before resolving fixed work; claim once before launch."""
        ...

    def inspect(
        self,
        assignment_id: str,
        target: ExecutionTarget | None,
        view: ResultView,
        cursor: str | None,
    ) -> ExecutionReadback | None:
        """Observe a matching attempt, or return None if no attempt exists."""
        ...

    def expire_results(
        self, lookup: Callable[[str, int], ExecutionTarget | None]
    ) -> RetentionSummary:
        """Expire only outputs of matching durable claims with confirmed stop."""
        ...
