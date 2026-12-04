from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

CommitId = Annotated[str, Field(pattern=r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")]
AssignmentId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
ExecutionId = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")]
ResultView = Literal["summary", "report", "files"]
TaskState = Literal["waiting", "running", "finished", "failed", "unknown"]
PublicationStatus = Literal["not_ready", "available", "missing", "expired", "unknown"]
RecoveryStatus = Literal["not_ready", "retained", "expired", "unknown"]


class ExecutionModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class AssignmentEvent(ExecutionModel):
    repository: str
    issue_number: Annotated[int, Field(gt=0, le=2**63 - 1)]
    actor_id: Annotated[int, Field(gt=0)]
    label_id: Annotated[int, Field(gt=0)]


EventOutcome = Literal["ignored", "already_claimed", "handled"]


class RetentionSummary(ExecutionModel):
    local_source_expired: int
    local_packet_expired: int
    published_packet_expired: int
    deferred: int


class OutputAvailability(ExecutionModel):
    status: PublicationStatus
    local_recovery: RecoveryStatus
    retained_until: str | None = None
    message: Annotated[str, Field(max_length=512)] | None = None


class SourceAvailability(OutputAvailability):
    location: str | None = None
    result_ref: str | None = None
    head_commit: CommitId | None = None


class PacketAvailability(OutputAvailability):
    artifact_location: str | None = None
    file_count: Annotated[int, Field(ge=0, le=256)] | None = None


class PacketFile(ExecutionModel):
    path: str
    size_bytes: int
    artifact_location: str


@dataclass(frozen=True)
class ExecutionTarget:
    """The assignment's issue binding and resolvable pinned source."""

    assignment_id: str
    issue_number: int
    repository: str
    source_id: str
    source_commit: str

    @property
    def result_ref(self) -> str:
        return f"refs/heads/dispatch/{self.assignment_id}/{self.source_commit}"


@dataclass(frozen=True)
class ExecutionWork:
    target: ExecutionTarget
    instructions: str
    confirm_input: Callable[[], bool]
    execution_id: str


@dataclass(frozen=True)
class ExecutionObservation:
    state: TaskState
    stop_confirmed: bool
    source: SourceAvailability
    packet: PacketAvailability


@dataclass(frozen=True)
class ExecutionReadback:
    observation: ExecutionObservation
    text: str | None = None
    files: list[PacketFile] | None = None
    next_cursor: str | None = None
