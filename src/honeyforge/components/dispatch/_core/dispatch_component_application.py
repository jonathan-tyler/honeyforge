from uuid import uuid4

from .assignment_execution import AssignmentExecution
from .assignment_readback import AssignmentReadback
from .assignment_records import AssignmentRecord, AssignmentRecords, Attempt, DispatchUnavailable
from .assignment_retention import AssignmentRetention
from .dispatch_contracts import (
    AssignmentEvent,
    AssignmentObservation,
    AssignmentResult,
    AssignmentSubmission,
    DispatchOptions,
    EventOutcome,
    PacketAvailability,
    ResultView,
    RetentionSummary,
    SourceAvailability,
    SubmissionOutcome,
)
from .forgejo_submission import ForgejoSubmission
from .source_catalog import SourceCatalog


class DispatchComponentApplication:
    def __init__(
        self,
        catalog: SourceCatalog,
        records: AssignmentRecords,
        forgejo: ForgejoSubmission,
        dispatch_namespace: str,
        readback: AssignmentReadback,
        execution: AssignmentExecution | None,
        retention: AssignmentRetention | None,
    ) -> None:
        self._catalog = catalog
        self._records = records
        self._forgejo = forgejo
        self._dispatch_namespace = dispatch_namespace
        self._readback = readback
        self._execution = execution
        self._retention = retention

    def get_dispatch_options(self, cursor: str | None = None) -> DispatchOptions:
        return self._catalog.page(cursor)

    def submit_assignment(self, submission: AssignmentSubmission) -> SubmissionOutcome:
        source = self._catalog.sources.get(submission.source_id)

        if source is None:
            return SubmissionOutcome(outcome="rejected", message="Source is not permitted")

        try:
            exists = self._forgejo.source_exists(source.repository, submission.source_commit)

            if not exists:
                return SubmissionOutcome(
                    outcome="rejected", message="Source commit could not be verified"
                )

            record = AssignmentRecord(
                uuid4().hex,
                submission,
                source_repository=source.repository,
                dispatch_namespace=self._dispatch_namespace,
            )
            self._records.preserve(record)
        except DispatchUnavailable:
            return SubmissionOutcome(
                outcome="rejected",
                message="Intake unavailable; issue create not attempted",
            )

        # The durable record precedes the sole create attempt. No recovery path writes.
        try:
            issue_number = self._forgejo.create_issue(record)
        except DispatchUnavailable:
            return SubmissionOutcome(
                outcome="unknown",
                assignment_id=record.assignment_id,
                message=(
                    "Issue creation is uncertain; no retry was made. "
                    "A new submit may duplicate work."
                ),
            )

        try:
            self._records.bind_issue(record.assignment_id, issue_number)
            confirmed = self._forgejo.request_dispatch(issue_number)

            if confirmed:
                self._records.confirm_dispatch(record.assignment_id)
                return SubmissionOutcome(
                    outcome="submitted",
                    assignment_id=record.assignment_id,
                    message=("Issue and dispatch request confirmed; worker start is not confirmed"),
                )
        except DispatchUnavailable:
            pass

        return SubmissionOutcome(
            outcome="partial",
            assignment_id=record.assignment_id,
            message="Issue known; dispatch unconfirmed. No retry was made.",
        )

    def get_assignment(self, assignment_id: str) -> AssignmentObservation:
        record = self._records.read(assignment_id)
        attempt = self._records.read_attempt(assignment_id)

        if attempt is not None:
            self._check_binding(record, attempt)
            return self._readback.observe(record, attempt)

        return self._waiting(record)

    def handle_assignment_event(self, event: AssignmentEvent) -> EventOutcome:
        if self._execution is None:
            raise DispatchUnavailable("Assignment execution is not configured")

        return self._execution.handle(event)

    def expire_results(self) -> RetentionSummary:
        if self._retention is None:
            raise DispatchUnavailable("Trusted Dispatch maintenance is not configured")

        return self._retention.expire()

    def _check_binding(self, record: AssignmentRecord, attempt: Attempt) -> None:
        if (
            record.dispatch_namespace != self._dispatch_namespace
            or attempt.assignment_id != record.assignment_id
            or attempt.issue_number != record.issue_number
            or attempt.repository != record.source_repository
        ):
            raise DispatchUnavailable("Assignment attempt binding could not be verified")

    def _waiting(self, record: AssignmentRecord) -> AssignmentObservation:
        requested = False

        if record.issue_number is not None and record.dispatch_namespace in (
            None,
            self._dispatch_namespace,
        ):
            try:
                requested = self._forgejo.dispatch_requested(record.issue_number)
            except DispatchUnavailable:
                pass

        message = (
            "Output is not ready; no task attempt was observed. "
            "Stop is unconfirmed; cleanup is withheld and retention has not begun."
        )

        return AssignmentObservation(
            assignment_id=record.assignment_id,
            source_id=record.submission.source_id,
            source_commit=record.submission.source_commit,
            state="waiting" if requested else "unknown",
            stop_confirmed=False,
            source=SourceAvailability(
                status="not_ready", local_recovery="not_ready", message=message
            ),
            packet=PacketAvailability(
                status="not_ready", local_recovery="not_ready", message=message
            ),
        )

    def get_assignment_result(
        self,
        assignment_id: str,
        view: ResultView = "summary",
        cursor: str | None = None,
    ) -> AssignmentResult:
        if view not in ("summary", "report", "files"):
            raise ValueError("Invalid result view")

        record = self._records.read(assignment_id)
        attempt = self._records.read_attempt(assignment_id)

        if attempt is not None:
            self._check_binding(record, attempt)
            return self._readback.result(record, attempt, view, cursor)

        if cursor is not None:
            raise ValueError("Invalid or expired result cursor; output is not ready")

        return AssignmentResult.from_observation(self._waiting(record), view)
