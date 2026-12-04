from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol

from .attempt_records import (
    Attempt,
    AttemptRecords,
    ExecutionUnavailable,
    FileIdentity,
    WorkspaceReceipt,
)
from .execution_contracts import (
    AssignmentEvent,
    EventOutcome,
    ExecutionTarget,
    ExecutionWork,
    PacketFile,
    TaskState,
)

TASK_TIMEOUT_SECONDS = 600
REPORT_LIMIT = 256 * 1024
PACKET_LIMIT = 20 * 1024 * 1024
PACKET_FILE_LIMIT = 256


@dataclass(frozen=True)
class TaskStop:
    succeeded: bool
    confirmed: bool
    collectable: bool = True


@dataclass(frozen=True)
class WorkerWorkspace:
    checkout: str
    instructions: str
    packet: str
    home: str


class WorkerProcess(Protocol):
    def available(self) -> bool: ...

    def run(
        self, workspace: WorkerWorkspace, timeout: int, on_started: Callable[[], None]
    ) -> TaskStop: ...


@dataclass(frozen=True)
class PublishedSource:
    location: str
    head_commit: str


@dataclass(frozen=True)
class PublishedPacket:
    artifact_location: str
    report: str
    files: tuple[PacketFile, ...]


@dataclass(frozen=True)
class CollectedPacket:
    digest: str
    content: bytes
    file_count: int
    storage_identity: FileIdentity | None


class TaskWorkspace(Protocol):
    def prepare(self, attempt: ExecutionTarget, instructions: str) -> WorkspaceReceipt | None: ...

    def checkout(self, attempt: ExecutionTarget) -> WorkerWorkspace: ...

    def source_head(self, attempt: ExecutionTarget) -> str | None: ...

    def collect_packet(
        self, attempt: ExecutionTarget, receipt: WorkspaceReceipt | None
    ) -> CollectedPacket: ...


class ResultPublication(Protocol):
    def publish_source(self, attempt: ExecutionTarget, head: str) -> None: ...

    def publish_packet(self, attempt: ExecutionTarget, packet: CollectedPacket) -> None: ...

    def read_source(self, attempt: ExecutionTarget) -> PublishedSource | None: ...

    def read_packet(self, attempt: ExecutionTarget, digest: str) -> PublishedPacket | None: ...

    def packet_location(self, attempt: ExecutionTarget) -> str: ...

    def source_location(self, attempt: ExecutionTarget) -> str | None: ...


@dataclass(frozen=True)
class ExecutionPolicy:
    repository: str
    actors: frozenset[int]
    label: int


class AssignmentSupervisor:
    def __init__(
        self,
        records: AttemptRecords,
        policy: ExecutionPolicy,
        workspace: TaskWorkspace,
        workers: Mapping[str, WorkerProcess],
        publication: ResultPublication,
        clock: Callable[[], float],
    ) -> None:
        self._records = records
        self._policy = policy
        self._workspace = workspace
        self._workers = workers
        self._publication = publication
        self._clock = clock

    def handle(
        self, event: AssignmentEvent, lookup: Callable[[int], ExecutionWork | None]
    ) -> EventOutcome:
        if (
            event.repository != self._policy.repository
            or event.actor_id not in self._policy.actors
            or event.label_id != self._policy.label
        ):
            return "ignored"

        work = lookup(event.issue_number)

        if work is None or work.target.issue_number != event.issue_number:
            return "ignored"

        inputs = work.target
        previous = self._records.read_attempt(inputs.assignment_id)

        if previous is not None:
            if not previous.matches_target(inputs):
                raise ExecutionUnavailable("Assignment claim binding could not be verified")

            return "already_claimed"

        worker = self._workers.get(work.execution_id)

        if worker is None or not worker.available() or not work.confirm_input():
            return "ignored"

        attempt = Attempt(
            assignment_id=inputs.assignment_id,
            repository=inputs.repository,
            issue_number=inputs.issue_number,
            publication_finished=False,
        )

        if not self._records.claim(attempt):
            return "already_claimed"

        self._execute(attempt, work, worker)
        return "handled"

    def _execute(self, attempt: Attempt, work: ExecutionWork, worker: WorkerProcess) -> None:
        inputs = work.target

        try:
            ownership = self._workspace.prepare(inputs, work.instructions)
            attempt = attempt.model_copy(
                update=dict(workspace=ownership, source_local=True, packet_local=True)
            )
        except ExecutionUnavailable:
            self._records.save_attempt(
                attempt.model_copy(update=dict(state="failed", collected=True))
            )
            return

        self._records.save_attempt(attempt)

        try:
            workspace = self._workspace.checkout(inputs)
        except ExecutionUnavailable:
            self._records.save_attempt(
                attempt.model_copy(update=dict(state="failed", collected=True))
            )
            return

        def record_start() -> None:
            nonlocal attempt
            attempt = attempt.model_copy(update=dict(state="running", started_at=self._clock()))
            self._records.save_attempt(attempt)

        stop = worker.run(workspace, TASK_TIMEOUT_SECONDS, record_start)
        stopped_at = self._clock() if stop.confirmed else None
        state: TaskState = (
            ("finished" if stop.succeeded else "failed") if stop.confirmed else "unknown"
        )
        skip_publication = stop.confirmed and not stop.collectable

        attempt = attempt.model_copy(
            update=dict(
                state=state,
                stopped_at=stopped_at,
                collected=skip_publication,
                publication_finished=skip_publication,
            )
        )
        self._records.save_attempt(attempt)

        if not stop.confirmed or not stop.collectable:
            return

        self._collect_and_publish(attempt, inputs)

    def _collect_and_publish(self, attempt: Attempt, inputs: ExecutionTarget) -> None:
        head = None
        packet = None

        try:
            head = self._workspace.source_head(inputs)
        except ExecutionUnavailable:
            pass

        try:
            packet = self._workspace.collect_packet(inputs, attempt.workspace)
        except ExecutionUnavailable:
            pass

        attempt = attempt.model_copy(
            update=dict(
                source_head=head,
                packet_digest=packet.digest if packet is not None else None,
                packet_file_count=packet.file_count if packet is not None else None,
                packet_archive=packet.storage_identity if packet is not None else None,
                collected=True,
            )
        )

        self._records.save_attempt(attempt)

        if head is not None:
            try:
                self._publication.publish_source(inputs, head)
            except ExecutionUnavailable:
                # A later read can distinguish a lost acknowledgment from nonarrival.
                pass
            else:
                attempt = attempt.model_copy(update=dict(source_published=True))

        if packet is not None:
            try:
                self._publication.publish_packet(inputs, packet)
            except ExecutionUnavailable:
                pass
            else:
                attempt = attempt.model_copy(update=dict(packet_published=True))

        self._records.save_attempt(attempt.model_copy(update=dict(publication_finished=True)))
