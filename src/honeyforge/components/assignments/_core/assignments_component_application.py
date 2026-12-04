import json
from uuid import uuid4

from ...executions import (
    ExecutionReadback,
    ExecutionsComponent,
    ExecutionTarget,
    ExecutionUnavailable,
    ExecutionWork,
    PacketAvailability,
    SourceAvailability,
)
from .assignment_contracts import (
    AssignmentObservation,
    AssignmentResult,
    AssignmentSubmission,
    DispatchOptions,
    ExecutionOption,
    ResultView,
    SubmissionOutcome,
)
from .assignment_records import AssignmentRecord, AssignmentRecords, AssignmentUnavailable
from .forgejo_submission import ForgejoSubmission
from .source_catalog import SourceCatalog


class AssignmentsComponentApplication:
    def __init__(
        self,
        catalog: SourceCatalog,
        records: AssignmentRecords,
        forgejo: ForgejoSubmission,
        dispatch_namespace: str,
        executions: ExecutionsComponent,
    ) -> None:
        self._catalog = catalog
        self._records = records
        self._forgejo = forgejo
        self._dispatch_namespace = dispatch_namespace
        self._executions = executions

    def get_dispatch_options(self, cursor: str | None = None) -> DispatchOptions:
        return self._catalog.page(cursor)

    def submit_assignment(self, submission: AssignmentSubmission) -> SubmissionOutcome:
        source = self._catalog.sources.get(submission.source_id)
        execution = self._catalog.execution(submission.execution_id)

        if source is None:
            return SubmissionOutcome(outcome="rejected", message="Source is not permitted")

        if execution is None:
            return SubmissionOutcome(outcome="rejected", message="Execution choice is not enabled")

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
        except AssignmentUnavailable:
            return SubmissionOutcome(
                outcome="rejected",
                message="Intake unavailable; issue create not attempted",
            )

        # The durable record precedes the sole create attempt. No recovery path writes.
        try:
            issue_number = self._forgejo.create_issue(record)
        except AssignmentUnavailable:
            return SubmissionOutcome(
                outcome="unknown",
                assignment_id=record.assignment_id,
                message=(
                    "Issue creation is uncertain; no retry was made. "
                    "A new submit may duplicate work."
                ),
            )

        try:
            target = ExecutionTarget(
                record.assignment_id,
                issue_number,
                source.repository,
                submission.source_id,
                submission.source_commit,
            )

            frozen_input = self._freeze(target, submission.instructions, execution)
            self._records.bind_issue(record.assignment_id, issue_number, frozen_input)

            if not self._forgejo.publish_input(record.assignment_id, frozen_input):
                raise AssignmentUnavailable("Frozen input was not confirmed")

            self._records.confirm_input(record.assignment_id)
        except AssignmentUnavailable:
            return SubmissionOutcome(
                outcome="partial",
                assignment_id=record.assignment_id,
                message="Issue known; frozen input unconfirmed. Dispatch was not requested.",
            )

        try:
            confirmed = self._forgejo.request_dispatch(issue_number)

            if confirmed:
                self._records.confirm_dispatch(record.assignment_id)
                return SubmissionOutcome(
                    outcome="submitted",
                    assignment_id=record.assignment_id,
                    message=("Issue and dispatch request confirmed; worker start is not confirmed"),
                )
        except AssignmentUnavailable:
            pass

        return SubmissionOutcome(
            outcome="partial",
            assignment_id=record.assignment_id,
            message="Issue known; dispatch unconfirmed. No retry was made.",
        )

    def _freeze(
        self, target: ExecutionTarget, instructions: str, execution: ExecutionOption
    ) -> bytes:
        # Keep queued Host/VM inputs byte-identical across an upgrade.
        route: dict[str, object]

        if execution.kind == "host-vm":
            route = {"format": 1, "host_vm": execution.execution_id}
        else:
            route = {"format": 2, "execution": execution.model_dump()}

        return json.dumps(
            {
                **route,
                "assignment_id": target.assignment_id,
                "dispatch_namespace": self._dispatch_namespace,
                "issue_number": target.issue_number,
                "source_repository": target.repository,
                "source_id": target.source_id,
                "source_commit": target.source_commit,
                "instructions": instructions,
                "result_repository": target.repository,
                "result_ref": target.result_ref,
            },
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")

    def _waiting(self, record: AssignmentRecord) -> AssignmentObservation:
        requested = False

        if record.issue_number is not None and record.dispatch_namespace in (
            None,
            self._dispatch_namespace,
        ):
            try:
                requested = self._forgejo.dispatch_requested(record.issue_number)
            except AssignmentUnavailable:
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

    def requested_work(self, issue_number: int) -> ExecutionWork | None:
        record = self._records.for_issue(issue_number)

        if record is None:
            return None

        target = self._target(record)
        source = self._catalog.sources.get(record.submission.source_id)
        execution = self._catalog.execution(record.submission.execution_id)

        if (
            execution is None
            or target is None
            or source is None
            or source.repository != target.repository
        ):
            return None

        if not self._forgejo.dispatch_requested(issue_number):
            return None

        instructions = record.submission.instructions
        expected_input = self._freeze(target, instructions, execution)

        def confirm_input() -> bool:
            frozen_input = record.frozen_input
            return (
                record.input_confirmed
                and frozen_input is not None
                and frozen_input == expected_input
                and self._forgejo.input_matches(record.assignment_id, frozen_input)
            )

        return ExecutionWork(target, instructions, confirm_input, execution.execution_id)

    def claimed_target(self, assignment_id: str, issue_number: int) -> ExecutionTarget | None:
        record = self._records.for_claim(assignment_id, issue_number, self._dispatch_namespace)
        return self._target(record) if record is not None else None

    def _target(self, record: AssignmentRecord) -> ExecutionTarget | None:
        if (
            record.issue_number is None
            or record.source_repository is None
            or record.dispatch_namespace != self._dispatch_namespace
        ):
            return None

        return ExecutionTarget(
            record.assignment_id,
            record.issue_number,
            record.source_repository,
            record.submission.source_id,
            record.submission.source_commit,
        )

    def get_assignment(self, assignment_id: str) -> AssignmentObservation:
        observation, _ = self._inspect(assignment_id, "summary", None)
        return observation

    def get_assignment_result(
        self,
        assignment_id: str,
        view: ResultView = "summary",
        cursor: str | None = None,
    ) -> AssignmentResult:
        if view not in ("summary", "report", "files"):
            raise ValueError("Invalid result view")

        observation, readback = self._inspect(assignment_id, view, cursor)
        result = AssignmentResult.from_observation(observation, view)

        if readback is None:
            return result

        return result.model_copy(
            update=dict(text=readback.text, files=readback.files, next_cursor=readback.next_cursor)
        )

    def _inspect(
        self, assignment_id: str, view: ResultView, cursor: str | None
    ) -> tuple[AssignmentObservation, ExecutionReadback | None]:
        record = self._records.read(assignment_id)

        try:
            readback = self._executions.inspect(assignment_id, self._target(record), view, cursor)
        except ExecutionUnavailable:
            raise AssignmentUnavailable("Assignment attempt could not be observed") from None

        if readback is None:
            if cursor is not None:
                raise ValueError("Invalid or expired result cursor; output is not ready")

            return self._waiting(record), None

        observed = readback.observation
        observation = AssignmentObservation(
            assignment_id=record.assignment_id,
            source_id=record.submission.source_id,
            source_commit=record.submission.source_commit,
            state=observed.state,
            stop_confirmed=observed.stop_confirmed,
            source=observed.source,
            packet=observed.packet,
        )

        return observation, readback
