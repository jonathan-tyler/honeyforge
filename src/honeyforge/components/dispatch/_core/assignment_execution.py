from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from .assignment_records import (
    AssignmentRecords,
    Attempt,
    DispatchUnavailable,
    FileIdentity,
    WorkspaceReceipt,
)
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
        return f"refs/heads/dispatch/{self.assignment_id}/{self.submission.source_commit}"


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
    file_count: int
    storage_identity: FileIdentity | None


class TaskWorkspace(Protocol):
    def prepare(self, attempt: AttemptInput) -> WorkspaceReceipt | None: ...

    def checkout(self, attempt: AttemptInput) -> None: ...

    def invoke(
        self, attempt: AttemptInput, timeout: int, on_started: Callable[[], None]
    ) -> TaskStop: ...

    def source_head(self, attempt: AttemptInput) -> str | None: ...

    def collect_packet(
        self, attempt: AttemptInput, receipt: WorkspaceReceipt | None
    ) -> CollectedPacket: ...


class ResultPublication(Protocol):
    def publish_source(self, attempt: AttemptInput, head: str) -> None: ...

    def publish_packet(self, attempt: AttemptInput, packet: CollectedPacket) -> None: ...

    def read_source(self, attempt: AttemptInput) -> PublishedSource | None: ...

    def read_packet(self, attempt: AttemptInput, digest: str) -> PublishedPacket | None: ...

    def packet_location(self, attempt: AttemptInput) -> str: ...

    def source_location(self, attempt: AttemptInput) -> str | None: ...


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
        clock: Callable[[], float],
    ) -> None:
        self._records = records
        self._catalog = catalog
        self._forgejo = forgejo
        self._policy = policy
        self._workspace = workspace
        self._publication = publication
        self._clock = clock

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
            publication_finished=False,
        )

        if not self._records.claim(attempt):
            return "already_claimed"

        inputs = AttemptInput(record.assignment_id, record.submission, source.repository)
        self._execute(attempt, inputs)
        return "handled"

    def _execute(self, attempt: Attempt, inputs: AttemptInput) -> None:
        try:
            ownership = self._workspace.prepare(inputs)
            attempt = attempt.model_copy(
                update=dict(workspace=ownership, source_local=True, packet_local=True)
            )
        except DispatchUnavailable:
            self._records.save_attempt(
                attempt.model_copy(update=dict(state="failed", collected=True))
            )
            return

        self._records.save_attempt(attempt)

        try:
            self._workspace.checkout(inputs)
        except DispatchUnavailable:
            self._records.save_attempt(
                attempt.model_copy(update=dict(state="failed", collected=True))
            )
            return

        def record_start() -> None:
            nonlocal attempt
            attempt = attempt.model_copy(update=dict(state="running", started_at=self._clock()))
            self._records.save_attempt(attempt)

        stop = self._workspace.invoke(inputs, TASK_TIMEOUT_SECONDS, record_start)
        stopped_at = self._clock() if stop.confirmed else None
        state: TaskState = (
            ("finished" if stop.succeeded else "failed") if stop.confirmed else "unknown"
        )

        attempt = attempt.model_copy(update=dict(state=state, stopped_at=stopped_at))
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
            packet = self._workspace.collect_packet(inputs, attempt.workspace)
        except DispatchUnavailable:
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
            except DispatchUnavailable:
                # A later read can distinguish a lost acknowledgment from nonarrival.
                pass
            else:
                attempt = attempt.model_copy(update=dict(source_published=True))

        if packet is not None:
            try:
                self._publication.publish_packet(inputs, packet)
            except DispatchUnavailable:
                pass
            else:
                attempt = attempt.model_copy(update=dict(packet_published=True))

        self._records.save_attempt(attempt.model_copy(update=dict(publication_finished=True)))
