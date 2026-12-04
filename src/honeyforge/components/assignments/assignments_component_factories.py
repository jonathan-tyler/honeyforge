from dataclasses import dataclass
from pathlib import Path

import httpx

from ..executions import ExecutionsComponent
from ._core.assignments_component_application import AssignmentsComponentApplication
from ._core.source_catalog import PermittedSource, SourceCatalog
from ._infrastructure.forgejo_assignment_gateway import ForgejoAssignmentGateway
from ._infrastructure.sqlite_assignment_records import SqliteAssignmentRecords
from .assignments_component import AssignmentsComponent


@dataclass(frozen=True)
class AssignmentSource:
    source_id: str
    description: str
    repository: str


def create_forgejo_assignments_component(
    client: httpx.Client,
    executions: ExecutionsComponent,
    *,
    origin: str,
    token: str,
    database: Path,
    dispatch_repository: str,
    dispatch_label: int,
    worker_description: str,
    host_vm: str,
    local_dev_container_id: str | None,
    sources: tuple[AssignmentSource, ...],
) -> AssignmentsComponent:
    catalog = SourceCatalog(
        tuple(
            PermittedSource(source.source_id, source.description, source.repository)
            for source in sources
        ),
        worker_description,
        host_vm,
        local_dev_container_id,
    )

    records = SqliteAssignmentRecords(database)
    forgejo = ForgejoAssignmentGateway(client, origin, token, dispatch_repository, dispatch_label)

    return AssignmentsComponentApplication(
        catalog, records, forgejo, f"{origin}/{dispatch_repository}", executions
    )
