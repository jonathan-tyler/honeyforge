from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

RepositoryName = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")]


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
    command: Annotated[tuple[str, ...], Field(min_length=1)]
    exclusive_packet_namespace: Annotated[bool, Field(strict=True)] = False

    @field_validator("storage")
    @classmethod
    def absolute_storage(cls, value: Path) -> Path:
        if not value.is_absolute() or ".." in value.parts:
            raise ValueError("Use an absolute task storage directory")

        return value

    @field_validator("command")
    @classmethod
    def fixed_executable(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not Path(value[0]).is_absolute() or any("\0" in item for item in value):
            raise ValueError("Use an absolute trusted task executable")

        return value


class ForgejoDispatchSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    base_url: str
    token: SecretStr
    database: Path
    dispatch_repository: RepositoryName
    dispatch_label: Annotated[int, Field(strict=True, gt=0)]
    worker_description: Annotated[str, Field(min_length=1, max_length=2048)]
    sources: tuple[ForgejoSourceSettings, ...]
    host_vm: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")] = "host-vm"
    git_username: Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]+$")] | None = None
    execution: ForgejoExecutionSettings | None = None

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
