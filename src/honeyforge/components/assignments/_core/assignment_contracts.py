from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ...executions import (
    CommitId as CommitId,
)
from ...executions import (
    ExecutionId,
    PacketAvailability,
    PacketFile,
    SourceAvailability,
    TaskState,
)
from ...executions import (
    ResultView as ResultView,
)

AssignmentId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
Cursor = Annotated[str, Field(min_length=1, max_length=2048)]


class AssignmentModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class SourceOption(AssignmentModel):
    source_id: str
    description: str


class ExecutionOption(AssignmentModel):
    execution_id: ExecutionId
    kind: Literal["host-vm", "local-podman-dev-container"]


class DispatchOptions(AssignmentModel):
    sources: list[SourceOption]
    worker_description: str
    executions: list[ExecutionOption]
    default_execution_id: ExecutionId
    next_cursor: str | None = None


class AssignmentSubmission(AssignmentModel):
    source_id: Annotated[str, Field(min_length=1, max_length=128)]
    source_commit: CommitId
    instructions: Annotated[str, Field(min_length=1, max_length=65536)]
    execution_id: ExecutionId | None = None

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


class SubmissionOutcome(AssignmentModel):
    outcome: Literal["submitted", "partial", "unknown", "rejected"]
    assignment_id: str | None = None
    message: Annotated[str, Field(max_length=512)]


class AssignmentObservation(AssignmentModel):
    assignment_id: str
    source_id: str
    source_commit: CommitId
    state: TaskState
    stop_confirmed: bool
    source: SourceAvailability
    packet: PacketAvailability


class AssignmentResult(AssignmentObservation):
    view: ResultView
    text: str | None = None
    files: list[PacketFile] | None = None
    next_cursor: str | None = None

    @classmethod
    def from_observation(
        cls, observation: AssignmentObservation, view: ResultView
    ) -> "AssignmentResult":
        return cls(
            assignment_id=observation.assignment_id,
            source_id=observation.source_id,
            source_commit=observation.source_commit,
            state=observation.state,
            stop_confirmed=observation.stop_confirmed,
            source=observation.source,
            packet=observation.packet,
            view=view,
        )
