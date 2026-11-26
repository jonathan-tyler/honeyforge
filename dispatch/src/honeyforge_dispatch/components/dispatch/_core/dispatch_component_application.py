from uuid import uuid4

from .assignment_records import AssignmentRecord, AssignmentRecords, DispatchUnavailable
from .dispatch_contracts import (
    AssignmentObservation,
    AssignmentResult,
    AssignmentSubmission,
    DispatchOptions,
    PacketAvailability,
    ResultView,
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
    ) -> None:
        self._catalog = catalog
        self._records = records
        self._forgejo = forgejo

    def get_dispatch_options(self, cursor: str | None = None) -> DispatchOptions:
        return self._catalog.page(cursor)

    def submit_assignment(self, submission: AssignmentSubmission) -> SubmissionOutcome:
        source = self._catalog.sources.get(submission.source_id)

        if source is None:
            return SubmissionOutcome(
                outcome="rejected", message="Source is not permitted"
            )

        try:
            exists = self._forgejo.source_exists(
                source.repository, submission.source_commit
            )

            if not exists:
                return SubmissionOutcome(
                    outcome="rejected", message="Source commit could not be verified"
                )

            record = AssignmentRecord(uuid4().hex, submission)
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
                    message=(
                        "Issue and dispatch request confirmed; "
                        "worker start is not confirmed"
                    ),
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
        requested = False

        if record.issue_number is not None:
            try:
                requested = self._forgejo.dispatch_requested(record.issue_number)
            except DispatchUnavailable:
                pass

        message = (
            "Output is not ready; this service does not execute tasks "
            "or publish output. "
            "Stop is unconfirmed; cleanup is withheld and retention has not begun."
        )

        return AssignmentObservation(
            assignment_id=assignment_id,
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

        # There is no output snapshot to page in this submission-only slice.
        if cursor is not None:
            raise ValueError("Invalid or expired result cursor; output is not ready")

        observation = self.get_assignment(assignment_id)
        return AssignmentResult(
            assignment_id=assignment_id,
            view=view,
            source=observation.source,
            packet=observation.packet,
        )
