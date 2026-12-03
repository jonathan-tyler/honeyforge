from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol

from .attempt_records import Attempt, AttemptRecords
from .execution_contracts import ExecutionTarget, RecoveryStatus, RetentionSummary

SOURCE_RETENTION = 3 * 86400
PACKET_RETENTION = 7 * 86400

CopyState = Literal["present", "absent", "unknown"]
LocalOutput = Literal["source", "packet"]
PacketExpiry = Literal["absent", "expired", "withheld"]


class WorkspaceRetention(Protocol):
    def local_copy(self, attempt: Attempt, output: LocalOutput) -> CopyState: ...

    def expire_local_copy(self, attempt: Attempt, output: LocalOutput) -> CopyState: ...


class PacketRetention(Protocol):
    def expire_packet(self, inputs: ExecutionTarget, digest: str) -> PacketExpiry: ...


@dataclass(frozen=True)
class LocalRecovery:
    status: RecoveryStatus
    retained_until: str | None = None
    message: str | None = None


def local_recovery(
    attempt: Attempt,
    output: LocalOutput,
    workspace: WorkspaceRetention | None,
    now: float,
) -> LocalRecovery:
    was_local = attempt.source_local if output == "source" else attempt.packet_local
    expired = attempt.local_source_expired if output == "source" else attempt.local_packet_expired
    observed = (
        workspace.local_copy(attempt, output)
        if workspace is not None and attempt.workspace is not None
        else None
    )

    stopped = attempt.confirmed_stop

    if stopped is None:
        retained = observed == "present" or (observed is None and was_local)
        return LocalRecovery("retained" if retained else "unknown")

    window = SOURCE_RETENTION if output == "source" else PACKET_RETENTION
    deadline = stopped + window
    retained_until = datetime.fromtimestamp(deadline, UTC).isoformat() if was_local else None

    if observed == "present" or (observed is None and was_local and not expired):
        if now < deadline:
            return LocalRecovery("retained", retained_until)

        detail = (
            "An owned local copy remains after its retention deadline."
            if observed == "present"
            else "A local copy was last recorded; its deletion and loss are not established."
        )
        return LocalRecovery("retained", retained_until, detail)

    if expired and observed in (None, "absent"):
        return LocalRecovery(
            "expired", retained_until, "No owned copy remained at the recorded local locations."
        )

    if not was_local and attempt.collected:
        return LocalRecovery("not_ready")

    return LocalRecovery(
        "unknown", retained_until, "Current recovery of the exact-owned local copies is unknown."
    )


class AssignmentRetention:
    def __init__(
        self,
        records: AttemptRecords,
        workspace: WorkspaceRetention,
        packets: PacketRetention,
        clock: Callable[[], float],
    ) -> None:
        self._records = records
        self._workspace = workspace
        self._packets = packets
        self._clock = clock

    def expire(self, lookup: Callable[[str, int], ExecutionTarget | None]) -> RetentionSummary:
        now = self._clock()
        source_count = packet_count = uploaded_count = deferred = 0

        for assignment_id, issue_number in self._records.claims():
            target = lookup(assignment_id, issue_number)

            if (
                target is None
                or target.assignment_id != assignment_id
                or target.issue_number != issue_number
            ):
                continue

            attempt = self._records.read_attempt(assignment_id)

            if attempt is None or not attempt.matches_target(target):
                continue

            stopped = attempt.confirmed_stop

            if stopped is None or now < stopped + SOURCE_RETENTION:
                continue

            # New attempts must not overlap collection/publication. Legacy collected
            # attempts can prove remote ownership by digest, but lack a local receipt.
            if attempt.publication_finished is False or not attempt.collected:
                deferred += 1
                continue

            source_expired = attempt.local_source_expired
            packet_expired = attempt.local_packet_expired
            uploaded_expired = attempt.published_packet_expired
            before = (source_expired, packet_expired, uploaded_expired)
            packet_due = now >= stopped + PACKET_RETENTION
            packet_status: PacketExpiry = "absent"

            if not source_expired:
                source_expired = self._workspace.expire_local_copy(attempt, "source") == "absent"
                source_count += source_expired

            if packet_due:
                if not packet_expired:
                    packet_expired = (
                        self._workspace.expire_local_copy(attempt, "packet") == "absent"
                    )
                    packet_count += packet_expired

                if not uploaded_expired and attempt.packet_digest is not None:
                    packet_status = self._packets.expire_packet(target, attempt.packet_digest)
                    uploaded_expired = packet_status == "expired"
                    uploaded_count += uploaded_expired

            if not source_expired or (
                packet_due and (not packet_expired or packet_status == "withheld")
            ):
                deferred += 1

            if before != (source_expired, packet_expired, uploaded_expired):
                self._records.save_attempt(
                    attempt.model_copy(
                        update=dict(
                            local_source_expired=source_expired,
                            local_packet_expired=packet_expired,
                            published_packet_expired=uploaded_expired,
                        )
                    )
                )

        return RetentionSummary(
            local_source_expired=source_count,
            local_packet_expired=packet_count,
            published_packet_expired=uploaded_count,
            deferred=deferred,
        )
