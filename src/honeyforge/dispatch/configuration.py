from pathlib import Path
from typing import Annotated, Self
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)

from ..components.executions import ExecutionId

RepositoryName = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")]


def absolute_path(value: Path) -> Path:
    if not value.is_absolute() or ".." in value.parts or "\0" in str(value):
        raise ValueError("Use an absolute operator path without traversal")

    return value


def fixed_executable(value: tuple[str, ...]) -> tuple[str, ...]:
    if not Path(value[0]).is_absolute() or any("\0" in item for item in value):
        raise ValueError("Use an absolute trusted task executable")

    return value


TaskCommand = Annotated[tuple[str, ...], Field(min_length=1), AfterValidator(fixed_executable)]


class ForgejoSourceSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    source_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")]
    description: Annotated[str, Field(min_length=1, max_length=1024)]
    repository: RepositoryName


class ForgejoExecutionSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    authorized_actors: Annotated[
        frozenset[Annotated[int, Field(strict=True, gt=0)]], Field(min_length=1)
    ]
    storage: Path
    command: TaskCommand
    exclusive_packet_namespace: Annotated[bool, Field(strict=True)] = False

    @field_validator("storage")
    @classmethod
    def absolute_storage(cls, value: Path) -> Path:
        if not value.is_absolute() or ".." in value.parts:
            raise ValueError("Use an absolute task storage directory")

        return value


class LocalDevContainerSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    execution_id: ExecutionId
    cli: Annotated[Path, AfterValidator(absolute_path)]
    podman: Annotated[Path, AfterValidator(absolute_path)]
    config: Annotated[Path, AfterValidator(absolute_path)]
    command: TaskCommand


class ForgejoDispatchSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    base_url: str
    token: SecretStr
    database: Path
    dispatch_repository: RepositoryName
    dispatch_label: Annotated[int, Field(strict=True, gt=0)]
    worker_description: Annotated[str, Field(min_length=1, max_length=2048)]
    sources: tuple[ForgejoSourceSettings, ...]
    host_vm: ExecutionId = "host-vm"
    git_username: Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]+$")] | None = None
    execution: ForgejoExecutionSettings | None = None
    local_dev_container: LocalDevContainerSettings | None = None

    @model_validator(mode="after")
    def valid_execution_choices(self) -> Self:
        local = self.local_dev_container

        if local is None:
            return self

        if self.execution is None:
            raise ValueError("Local Dev Container execution requires supervisor settings")

        if local.execution_id == self.host_vm:
            raise ValueError("Execution IDs must be unique")

        return self

    @field_validator("base_url")
    @classmethod
    def validate_origin(cls, value: str) -> str:
        parsed = urlsplit(value)
        local_http = parsed.scheme == "http" and parsed.hostname in (
            "127.0.0.1",
            "localhost",
            "::1",
        )

        if (
            (parsed.scheme != "https" and not local_http)
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("Use an HTTPS Forgejo URL without credentials or query")

        return value.rstrip("/")

    @field_validator("sources")
    @classmethod
    def unique_sources(
        cls, value: tuple[ForgejoSourceSettings, ...]
    ) -> tuple[ForgejoSourceSettings, ...]:
        if len({source.source_id for source in value}) != len(value):
            raise ValueError("Source IDs must be unique")

        return value
