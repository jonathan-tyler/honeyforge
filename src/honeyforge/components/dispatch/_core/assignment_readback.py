import hashlib
import hmac
import secrets
from collections.abc import Callable

from .assignment_execution import (
    TASK_TIMEOUT_SECONDS,
    AttemptInput,
    PublishedPacket,
    PublishedSource,
    ResultPublication,
)
from .assignment_records import AssignmentRecord, Attempt, DispatchUnavailable
from .assignment_retention import (
    PACKET_RETENTION,
    LocalRecovery,
    WorkspaceRetention,
    local_recovery,
)
from .dispatch_contracts import (
    AssignmentObservation,
    AssignmentResult,
    PacketAvailability,
    PublicationStatus,
    ResultView,
    SourceAvailability,
    TaskState,
)

REPORT_PAGE = 16 * 1024
FILE_PAGE = 50
CURSOR_LIFETIME = 900


class AssignmentReadback:
    def __init__(
        self,
        publication: ResultPublication,
        workspace: WorkspaceRetention | None,
        clock: Callable[[], float],
    ) -> None:
        self._publication = publication
        self._workspace = workspace
        self._clock = clock
        self._cursor_key = secrets.token_bytes(32)

    def observe(self, record: AssignmentRecord, attempt: Attempt) -> AssignmentObservation:
        observation, _ = self._read(record, attempt)
        return observation

    def result(
        self,
        record: AssignmentRecord,
        attempt: Attempt,
        view: ResultView,
        cursor: str | None,
    ) -> AssignmentResult:
        observation, packet = self._read(record, attempt)
        snapshot = attempt.packet_digest
        result = AssignmentResult.from_observation(observation, view)

        if view == "summary" or packet is None or snapshot is None:
            if cursor is not None:
                raise ValueError("No pageable output in this view")

            return result

        identity = f"{record.assignment_id}:{snapshot}:{view}"
        offset, expiry = self._position(identity, cursor)

        if view == "report":
            report = packet.report.encode("utf-8")

            if offset and offset >= len(report):
                raise ValueError("Report offset outside snapshot")

            end = min(offset + REPORT_PAGE, len(report))

            while end < len(report) and report[end] & 0xC0 == 0x80:
                end -= 1

            return result.model_copy(
                update=dict(
                    text=report[offset:end].decode("utf-8"),
                    next_cursor=self._next(identity, end, len(report), expiry),
                )
            )

        if offset and (offset >= len(packet.files) or offset % FILE_PAGE):
            raise ValueError("File offset outside snapshot")

        end = offset + FILE_PAGE
        return result.model_copy(
            update=dict(
                files=list(packet.files[offset:end]),
                next_cursor=self._next(identity, end, len(packet.files), expiry),
            )
        )

    def _read(
        self, record: AssignmentRecord, attempt: Attempt
    ) -> tuple[AssignmentObservation, PublishedPacket | None]:
        inputs = AttemptInput(record.assignment_id, record.submission, attempt.repository)
        now = self._clock()
        state = _state(attempt, now)
        source_status, source = self._source(inputs, attempt, state)
        packet_status, packet = self._packet(inputs, attempt, state)
        source_recovery = local_recovery(attempt, "source", self._workspace, now)
        packet_recovery = local_recovery(attempt, "packet", self._workspace, now)
        source_location = source.location if source is not None else None
        packet_location = packet.artifact_location if packet is not None else None

        if source_location is None and attempt.source_published:
            source_location = self._publication.source_location(inputs)

        if packet_location is None and (
            attempt.packet_published or attempt.published_packet_expired
        ):
            packet_location = self._publication.packet_location(inputs)

        stopped = attempt.confirmed_stop
        no_stop = stopped is None
        packet_overdue = stopped is not None and now >= stopped + PACKET_RETENTION
        observation = AssignmentObservation(
            assignment_id=record.assignment_id,
            source_id=record.submission.source_id,
            source_commit=record.submission.source_commit,
            state=state,
            stop_confirmed=not no_stop,
            source=SourceAvailability(
                status=source_status,
                local_recovery=source_recovery.status,
                retained_until=source_recovery.retained_until,
                message=_message(source_status, source_recovery, no_stop),
                location=source_location,
                result_ref=inputs.result_ref if source_location is not None else None,
                head_commit=attempt.source_head,
            ),
            packet=PacketAvailability(
                status=packet_status,
                local_recovery=packet_recovery.status,
                retained_until=packet_recovery.retained_until,
                message=_message(packet_status, packet_recovery, no_stop, overdue=packet_overdue),
                artifact_location=packet_location,
                file_count=len(packet.files) if packet is not None else attempt.packet_file_count,
            ),
        )

        return observation, packet

    def _source(
        self, inputs: AttemptInput, attempt: Attempt, state: TaskState
    ) -> tuple[PublicationStatus, PublishedSource | None]:
        if attempt.source_head is None:
            return _uncollected(attempt, state), None

        try:
            source = self._publication.read_source(inputs)
        except DispatchUnavailable:
            return "unknown", None

        if source is None:
            return "missing", None

        if source.head_commit != attempt.source_head:
            return "unknown", None

        return "available", source

    def _packet(
        self, inputs: AttemptInput, attempt: Attempt, state: TaskState
    ) -> tuple[PublicationStatus, PublishedPacket | None]:
        if attempt.packet_digest is None:
            return _uncollected(attempt, state), None

        try:
            packet = self._publication.read_packet(inputs, attempt.packet_digest)
        except DispatchUnavailable:
            return "unknown", None

        if packet is None:
            return ("expired" if attempt.published_packet_expired else "missing"), None

        return "available", packet

    def _position(self, identity: str, cursor: str | None) -> tuple[int, int]:
        if cursor is None:
            return 0, int(self._clock()) + CURSOR_LIFETIME

        try:
            offset_text, expiry_text, signature = cursor.split(".")
            offset, expiry = int(offset_text), int(expiry_text)

            if (
                offset <= 0
                or expiry <= self._clock()
                or cursor != f"{offset}.{expiry}.{signature}"
                or not hmac.compare_digest(self._sign(identity, offset, expiry), signature)
            ):
                raise ValueError
        except (ValueError, TypeError):
            raise ValueError("Invalid or expired result cursor") from None

        return offset, expiry

    def _sign(self, identity: str, offset: int, expiry: int) -> str:
        return hmac.new(
            self._cursor_key, f"{identity}:{offset}:{expiry}".encode(), hashlib.sha256
        ).hexdigest()

    def _next(self, identity: str, end: int, size: int, expiry: int) -> str | None:
        if end >= size:
            return None

        return f"{end}.{expiry}.{self._sign(identity, end, expiry)}"


def _state(attempt: Attempt, now: float) -> TaskState:
    if attempt.state == "running" and (
        attempt.started_at is None or now >= attempt.started_at + TASK_TIMEOUT_SECONDS
    ):
        return "unknown"

    return attempt.state


def _uncollected(attempt: Attempt, state: TaskState) -> PublicationStatus:
    if attempt.collected:
        return "missing"

    return "unknown" if state == "unknown" else "not_ready"


def _message(
    status: PublicationStatus, recovery: LocalRecovery, no_stop: bool, *, overdue: bool = False
) -> str | None:
    if no_stop:
        return "Stop is unconfirmed; cleanup is withheld and retention has not begun."

    publication = None

    if status in ("missing", "unknown"):
        publication = "No matching readable publication was established."
    elif status == "expired":
        publication = "The recorded published packet expired."
    elif status == "available" and overdue:
        publication = "The published packet remains available after its retention deadline."

    return " ".join(part for part in (publication, recovery.message) if part) or None
