from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from ._core.dispatch_component_application import DispatchComponentApplication
from ._core.source_catalog import PermittedSource, SourceCatalog
from ._infrastructure.forgejo_assignment_gateway import ForgejoAssignmentGateway
from ._infrastructure.sqlite_assignment_records import SqliteAssignmentRecords
from .dispatch_component import DispatchComponent

RepositoryName = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")]


class ForgejoSourceSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    source_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")]
    description: Annotated[str, Field(min_length=1, max_length=1024)]
    repository: RepositoryName


class ForgejoDispatchSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    base_url: str
    token: SecretStr
    database: Path
    dispatch_repository: RepositoryName
    dispatch_label: Annotated[int, Field(strict=True, gt=0)]
    worker_description: Annotated[str, Field(min_length=1, max_length=2048)]
    sources: tuple[ForgejoSourceSettings, ...]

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
    settings: ForgejoDispatchSettings, client: httpx.Client
) -> DispatchComponent:
    catalog = SourceCatalog(
        tuple(
            PermittedSource(source.source_id, source.description, source.repository)
            for source in settings.sources
        ),
        settings.worker_description,
    )

    return DispatchComponentApplication(
        catalog,
        SqliteAssignmentRecords(settings.database),
        ForgejoAssignmentGateway(
            client,
            settings.base_url,
            settings.token.get_secret_value(),
            settings.dispatch_repository,
            settings.dispatch_label,
        ),
    )
