import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from .assignment_records import AssignmentRecords, Attempt, DispatchUnavailable
from .dispatch_contracts import (
    AssignmentEvent,
    AssignmentSubmission,
    EventOutcome,
    PacketFile,
    TaskState,
)
from .forgejo_submission import ForgejoSubmission
from .source_catalog import SourceCatalog

TASK_TIMEOUT_SECONDS = 600
REPORT_LIMIT = 256 * 1024
PACKET_LIMIT = 20 * 1024 * 1024
PACKET_FILE_LIMIT = 256


@dataclass(frozen=True)
class AttemptInput:
    assignment_id: str
    submission: AssignmentSubmission
    repository: str

    @property
    def result_ref(self) -> str:
        return (
            f"refs/heads/dispatch/{self.assignment_id}/{self.submission.source_commit}"
        )


@dataclass(frozen=True)
class TaskStop:
    succeeded: bool
    confirmed: bool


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


class TaskWorkspace(Protocol):
    def prepare(self, attempt: AttemptInput) -> None: ...

    def invoke(
        self, attempt: AttemptInput, timeout: int, on_started: Callable[[], None]
    ) -> TaskStop: ...

    def source_head(self, attempt: AttemptInput) -> str | None: ...

    def collect_packet(self, attempt: AttemptInput) -> CollectedPacket: ...

    def local_data(self, attempt: AttemptInput) -> tuple[bool, bool]: ...


class ResultPublication(Protocol):
    def publish_source(self, attempt: AttemptInput, head: str) -> None: ...

    def publish_packet(
        self, attempt: AttemptInput, packet: CollectedPacket
    ) -> None: ...

    def read_source(self, attempt: AttemptInput) -> PublishedSource | None: ...

    def read_packet(
        self, attempt: AttemptInput, digest: str
    ) -> PublishedPacket | None: ...


@dataclass(frozen=True)
class ExecutionPolicy:
    repository: str
    origin: str
    actors: frozenset[int]
    label: int


class AssignmentExecution:
    def __init__(
        self,
        records: AssignmentRecords,
        catalog: SourceCatalog,
        forgejo: ForgejoSubmission,
        policy: ExecutionPolicy,
        workspace: TaskWorkspace,
        publication: ResultPublication,
    ) -> None:
        self._records = records
        self._catalog = catalog
        self._forgejo = forgejo
        self._policy = policy
        self._workspace = workspace
        self._publication = publication

    def handle(self, event: AssignmentEvent) -> EventOutcome:
        if (
            event.repository != self._policy.repository
            or event.actor_id not in self._policy.actors
            or event.label_id != self._policy.label
        ):
            return "ignored"

        record = self._records.for_issue(event.issue_number)

        if record is None:
            return "ignored"

        source = self._catalog.sources.get(record.submission.source_id)

        if (
            source is None
            or record.source_repository != source.repository
            or record.dispatch_namespace != self._policy.origin
            or not self._forgejo.dispatch_requested(event.issue_number)
        ):
            return "ignored"

        attempt = Attempt(
            assignment_id=record.assignment_id,
            repository=source.repository,
            issue_number=event.issue_number,
        )

        if not self._records.claim(attempt):
            return "already_claimed"

        inputs = AttemptInput(
            record.assignment_id, record.submission, source.repository
        )
        self._execute(attempt, inputs)
        return "handled"

    def _execute(self, attempt: Attempt, inputs: AttemptInput) -> None:
        try:
            self._workspace.prepare(inputs)
        except DispatchUnavailable:
            source_local, packet_local = self._workspace.local_data(inputs)
            self._records.save_attempt(
                attempt.model_copy(
                    update=dict(
                        state="failed",
                        stopped_at=time.time(),
                        source_local=source_local,
                        packet_local=packet_local,
                        collected=True,
                    )
                )
            )
            return

        source_local, packet_local = self._workspace.local_data(inputs)
        attempt = attempt.model_copy(
            update=dict(source_local=source_local, packet_local=packet_local)
        )

        self._records.save_attempt(attempt)

        def record_start() -> None:
            nonlocal attempt
            attempt = attempt.model_copy(
                update=dict(state="running", started_at=time.time())
            )
            self._records.save_attempt(attempt)

        stop = self._workspace.invoke(inputs, TASK_TIMEOUT_SECONDS, record_start)
        source_local, packet_local = self._workspace.local_data(inputs)
        stopped_at = time.time() if stop.confirmed else None
        state: TaskState = (
            ("finished" if stop.succeeded else "failed")
            if stop.confirmed
            else "unknown"
        )

        attempt = attempt.model_copy(
            update=dict(
                state=state,
                stopped_at=stopped_at,
                source_local=source_local,
                packet_local=packet_local,
            )
        )
        self._records.save_attempt(attempt)

        if not stop.confirmed:
            return

        self._collect_and_publish(attempt, inputs)

    def _collect_and_publish(self, attempt: Attempt, inputs: AttemptInput) -> None:
        head = None
        packet = None

        try:
            head = self._workspace.source_head(inputs)
        except DispatchUnavailable:
            pass

        try:
            packet = self._workspace.collect_packet(inputs)
        except DispatchUnavailable:
            pass

        self._records.save_attempt(
            attempt.model_copy(
                update=dict(
                    source_head=head,
                    packet_digest=packet.digest if packet is not None else None,
                    collected=True,
                )
            )
        )

        if head is not None:
            try:
                self._publication.publish_source(inputs, head)
            except DispatchUnavailable:
                # A later read can distinguish a lost acknowledgment from nonarrival.
                pass

        if packet is not None:
            try:
                self._publication.publish_packet(inputs, packet)
            except DispatchUnavailable:
                pass
