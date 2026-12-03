from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from ._core.assignment_execution import AssignmentExecution, ExecutionPolicy
from ._core.assignment_readback import AssignmentReadback
from ._core.assignment_retention import AssignmentRetention
from ._core.dispatch_component_application import DispatchComponentApplication
from ._core.source_catalog import PermittedSource, SourceCatalog
from ._infrastructure.clock import wall_time
from ._infrastructure.forgejo_assignment_gateway import ForgejoAssignmentGateway
from ._infrastructure.forgejo_results import ForgejoResults
from ._infrastructure.git_results import ForgejoGit
from ._infrastructure.sqlite_assignment_records import SqliteAssignmentRecords
from ._infrastructure.task_workspace import GitTaskWorkspace
from ._infrastructure.workspace_retention import FileWorkspaceRetention
from .dispatch_component import DispatchComponent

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


def create_forgejo_dispatch_component(
    settings: ForgejoDispatchSettings,
    client: httpx.Client,
    *,
    maintenance_repository: str | None = None,
) -> DispatchComponent:
    configuration = settings.execution

    if maintenance_repository is not None and (
        maintenance_repository != settings.dispatch_repository or configuration is None
    ):
        raise ValueError(
            "Maintenance requires the configured trusted Actions repository and storage"
        )

    catalog = SourceCatalog(
        tuple(
            PermittedSource(source.source_id, source.description, source.repository)
            for source in settings.sources
        ),
        settings.worker_description,
    )

    token = settings.token.get_secret_value()
    records = SqliteAssignmentRecords(settings.database)
    forgejo = ForgejoAssignmentGateway(
        client,
        settings.base_url,
        token,
        settings.dispatch_repository,
        settings.dispatch_label,
    )

    namespace = f"{settings.base_url}/{settings.dispatch_repository}"
    git = (
        ForgejoGit(settings.base_url, settings.git_username, token)
        if settings.git_username is not None
        else None
    )

    publication = ForgejoResults(
        client,
        settings.base_url,
        settings.dispatch_repository.split("/", 1)[0],
        token,
        forgejo,
        git,
        configuration.storage if configuration is not None else None,
        exclusive_packet_namespace=(
            maintenance_repository is not None
            and configuration is not None
            and configuration.exclusive_packet_namespace
        ),
    )

    execution = None
    retention = None
    local = FileWorkspaceRetention(configuration.storage) if configuration is not None else None

    if configuration is not None:
        if git is None:
            raise ValueError("Execution requires a configured Git username")

        execution = AssignmentExecution(
            records,
            catalog,
            forgejo,
            ExecutionPolicy(
                settings.dispatch_repository,
                namespace,
                configuration.authorized_actors,
                settings.dispatch_label,
            ),
            GitTaskWorkspace(configuration.storage, configuration.command, git),
            publication,
            wall_time,
        )

    if maintenance_repository is not None and local is not None:
        retention = AssignmentRetention(records, namespace, local, publication, wall_time)

    return DispatchComponentApplication(
        catalog,
        records,
        forgejo,
        namespace,
        AssignmentReadback(publication, local, wall_time),
        execution,
        retention,
    )
