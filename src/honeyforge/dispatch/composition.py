from pathlib import Path

import httpx
from pydantic import ValidationError

from ..components.assignments import AssignmentsComponent
from ..components.assignments.assignments_component_factories import (
    AssignmentSource,
    create_forgejo_assignments_component,
)
from ..components.executions import ExecutionsComponent
from ..components.executions.executions_component_factories import (
    ForgejoWorker,
    LocalDevContainer,
    create_forgejo_executions_component,
)
from .configuration import ForgejoDispatchSettings


def create_components(
    config_file: Path, client: httpx.Client, *, maintenance_repository: str | None = None
) -> tuple[AssignmentsComponent, ExecutionsComponent]:
    try:
        settings = ForgejoDispatchSettings.model_validate_json(config_file.read_bytes())
    except (OSError, ValidationError, ValueError):
        raise ValueError("Dispatch configuration is invalid or unreadable") from None

    runtime = settings.execution
    local = settings.local_dev_container
    token = settings.token.get_secret_value()
    worker = (
        ForgejoWorker(
            runtime.storage,
            runtime.command,
            runtime.authorized_actors,
            settings.host_vm,
            LocalDevContainer(
                local.execution_id, local.cli, local.podman, local.config, local.command
            )
            if local is not None
            else None,
        )
        if runtime is not None
        else None
    )

    executions = create_forgejo_executions_component(
        client,
        origin=settings.base_url,
        token=token,
        database=settings.database,
        dispatch_repository=settings.dispatch_repository,
        dispatch_label=settings.dispatch_label,
        git_username=settings.git_username,
        worker=worker,
        maintenance_repository=maintenance_repository,
        exclusive_packet_namespace=runtime is not None and runtime.exclusive_packet_namespace,
    )

    assignments = create_forgejo_assignments_component(
        client,
        executions,
        origin=settings.base_url,
        token=token,
        database=settings.database,
        dispatch_repository=settings.dispatch_repository,
        dispatch_label=settings.dispatch_label,
        worker_description=settings.worker_description,
        host_vm=settings.host_vm,
        local_dev_container_id=local.execution_id if local is not None else None,
        sources=tuple(
            AssignmentSource(source.source_id, source.description, source.repository)
            for source in settings.sources
        ),
    )

    return assignments, executions
