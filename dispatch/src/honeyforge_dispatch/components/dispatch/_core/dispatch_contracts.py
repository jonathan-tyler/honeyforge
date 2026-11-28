from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

CommitId = Annotated[str, Field(pattern=r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")]
AssignmentId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
Cursor = Annotated[str, Field(min_length=1, max_length=2048)]
ResultView = Literal["summary", "report", "files"]
TaskState = Literal["waiting", "running", "finished", "failed", "unknown"]
PublicationStatus = Literal["not_ready", "available", "missing", "expired", "unknown"]
RecoveryStatus = Literal["not_ready", "retained", "expired", "unknown"]


class DispatchModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class SourceOption(DispatchModel):
    source_id: str
    description: str


class DispatchOptions(DispatchModel):
    sources: list[SourceOption]
    worker_description: str
    next_cursor: str | None = None


class AssignmentSubmission(DispatchModel):
    source_id: Annotated[str, Field(min_length=1, max_length=128)]
    source_commit: CommitId
    instructions: Annotated[str, Field(min_length=1, max_length=65536)]

    @field_validator("instructions")
    @classmethod
    def bound_utf8_instructions(cls, value: str) -> str:
        try:
            encoded = value.encode("utf-8")
        except UnicodeEncodeError:
            raise ValueError("Instructions must be valid UTF-8") from None

        if len(encoded) > 65536 or not value.strip():
            raise ValueError("Instructions must contain text within 64 KiB UTF-8")

        return value


class AssignmentEvent(DispatchModel):
    repository: str
    issue_number: Annotated[int, Field(gt=0, le=2**63 - 1)]
    actor_id: Annotated[int, Field(gt=0)]
    label_id: Annotated[int, Field(gt=0)]


EventOutcome = Literal["ignored", "already_claimed", "handled"]


class SubmissionOutcome(DispatchModel):
    outcome: Literal["submitted", "partial", "unknown", "rejected"]
    assignment_id: str | None = None
    message: Annotated[str, Field(max_length=512)]


class OutputAvailability(DispatchModel):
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


class AssignmentObservation(DispatchModel):
    assignment_id: str
    source_id: str
    source_commit: CommitId
    state: TaskState
    stop_confirmed: bool
    source: SourceAvailability
    packet: PacketAvailability


class PacketFile(DispatchModel):
    path: str
    size_bytes: int
    artifact_location: str


class AssignmentResult(DispatchModel):
    assignment_id: str
    view: ResultView
    source: SourceAvailability
    packet: PacketAvailability
    text: str | None = None
    files: list[PacketFile] | None = None
    next_cursor: str | None = None
