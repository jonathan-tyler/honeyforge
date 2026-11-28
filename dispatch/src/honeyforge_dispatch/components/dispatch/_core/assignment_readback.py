import hashlib
import hmac
import secrets
import time
from datetime import UTC, datetime, timedelta

from .assignment_execution import (
    TASK_TIMEOUT_SECONDS,
    AttemptInput,
    PublishedPacket,
    PublishedSource,
    ResultPublication,
)
from .assignment_records import AssignmentRecord, Attempt, DispatchUnavailable
from .dispatch_contracts import (
    AssignmentObservation,
    AssignmentResult,
    PacketAvailability,
    PublicationStatus,
    RecoveryStatus,
    ResultView,
    SourceAvailability,
    TaskState,
)

REPORT_PAGE = 16 * 1024
FILE_PAGE = 50
CURSOR_LIFETIME = 900


class AssignmentReadback:
    def __init__(self, publication: ResultPublication) -> None:
        self._publication = publication
        self._cursor_key = secrets.token_bytes(32)

    def observe(
        self, record: AssignmentRecord, attempt: Attempt
    ) -> AssignmentObservation:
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
        result = AssignmentResult(
            assignment_id=record.assignment_id,
            view=view,
            source=observation.source,
            packet=observation.packet,
        )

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
        inputs = AttemptInput(
            record.assignment_id, record.submission, attempt.repository
        )
        now = time.time()
        state = _state(attempt, now)
        source_status, source = self._source(inputs, attempt, state)
        packet_status, packet = self._packet(inputs, attempt, state)
        source_recovery, source_until = _recovery(
            attempt.source_local, attempt.stopped_at, 3, now
        )

        packet_recovery, packet_until = _recovery(
            attempt.packet_local, attempt.stopped_at, 7, now
        )

        no_stop = attempt.stopped_at is None
        observation = AssignmentObservation(
            assignment_id=record.assignment_id,
            source_id=record.submission.source_id,
            source_commit=record.submission.source_commit,
            state=state,
            stop_confirmed=not no_stop,
            source=SourceAvailability(
                status=source_status,
                local_recovery=source_recovery,
                retained_until=source_until,
                message=_message(source_status, source_recovery, no_stop),
                location=source.location if source is not None else None,
                result_ref=inputs.result_ref if source is not None else None,
                head_commit=source.head_commit if source is not None else None,
            ),
            packet=PacketAvailability(
                status=packet_status,
                local_recovery=packet_recovery,
                retained_until=packet_until,
                message=_message(packet_status, packet_recovery, no_stop),
                artifact_location=packet.artifact_location
                if packet is not None
                else None,
                file_count=len(packet.files) if packet is not None else None,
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

        return ("missing", None) if packet is None else ("available", packet)

    def _position(self, identity: str, cursor: str | None) -> tuple[int, int]:
        if cursor is None:
            return 0, int(time.time()) + CURSOR_LIFETIME

        try:
            offset_text, expiry_text, signature = cursor.split(".")
            offset, expiry = int(offset_text), int(expiry_text)

            if (
                offset <= 0
                or expiry <= time.time()
                or cursor != f"{offset}.{expiry}.{signature}"
                or not hmac.compare_digest(
                    self._sign(identity, offset, expiry), signature
                )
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


def _recovery(
    owned: bool, stopped_at: float | None, days: int, now: float
) -> tuple[RecoveryStatus, str | None]:
    if stopped_at is None:
        return ("retained" if owned else "unknown"), None

    if not owned:
        return "not_ready", None

    deadline = datetime.fromtimestamp(stopped_at, UTC) + timedelta(days=days)
    return (
        "retained" if now < deadline.timestamp() else "expired"
    ), deadline.isoformat()


def _message(
    status: PublicationStatus, recovery: RecoveryStatus, no_stop: bool
) -> str | None:
    if no_stop:
        return "Stop is unconfirmed; cleanup is withheld and retention has not begun."

    if recovery == "expired":
        return "Local recovery deadline passed; deletion and loss are not established."

    if status in ("missing", "unknown"):
        return "No matching readable publication was established."

    return None
