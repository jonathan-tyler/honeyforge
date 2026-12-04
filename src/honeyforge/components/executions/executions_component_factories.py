from dataclasses import dataclass
from pathlib import Path

import httpx

from ._core.execute import AssignmentSupervisor, ExecutionPolicy, WorkerProcess
from ._core.executions_component_application import ExecutionsComponentApplication
from ._core.result_readback import ResultReadback
from ._core.retention import AssignmentRetention
from ._infrastructure.clock import wall_time
from ._infrastructure.dev_container_worker import DevContainerWorker
from ._infrastructure.forgejo_results import ForgejoResults
from ._infrastructure.git_results import ForgejoGit
from ._infrastructure.host_vm_worker import HostVmWorker
from ._infrastructure.sqlite_attempt_records import SqliteAttemptRecords
from ._infrastructure.task_workspace import GitTaskWorkspace
from ._infrastructure.workspace_retention import FileWorkspaceRetention
from .executions_component import ExecutionsComponent


@dataclass(frozen=True)
class LocalDevContainer:
    execution_id: str
    cli: Path
    podman: Path
    config: Path
    command: tuple[str, ...]


@dataclass(frozen=True)
class ForgejoWorker:
    storage: Path
    command: tuple[str, ...]
    authorized_actors: frozenset[int]
    host_vm: str
    local_dev_container: LocalDevContainer | None


def create_forgejo_executions_component(
    client: httpx.Client,
    *,
    origin: str,
    token: str,
    database: Path,
    dispatch_repository: str,
    dispatch_label: int,
    git_username: str | None,
    worker: ForgejoWorker | None,
    maintenance_repository: str | None,
    exclusive_packet_namespace: bool,
) -> ExecutionsComponent:
    if maintenance_repository is not None and (
        maintenance_repository != dispatch_repository or worker is None
    ):
        raise ValueError(
            "Maintenance requires the configured trusted Actions repository and storage"
        )

    git = ForgejoGit(origin, git_username, token) if git_username is not None else None

    if worker is not None and git is None:
        raise ValueError("Execution requires a configured Git username")

    records = SqliteAttemptRecords(database)
    storage = worker.storage if worker is not None else None
    publication = ForgejoResults(
        client,
        origin,
        dispatch_repository.split("/", 1)[0],
        token,
        git,
        storage,
        exclusive_packet_namespace=(
            maintenance_repository is not None and exclusive_packet_namespace
        ),
    )

    local = FileWorkspaceRetention(storage) if storage is not None else None
    execution = None
    retention = None

    if worker is not None and git is not None:
        workers: dict[str, WorkerProcess] = {worker.host_vm: HostVmWorker(worker.command)}
        dev_container = worker.local_dev_container

        if dev_container is not None:
            workers[dev_container.execution_id] = DevContainerWorker(
                dev_container.cli, dev_container.podman, dev_container.config, dev_container.command
            )

        execution = AssignmentSupervisor(
            records,
            ExecutionPolicy(dispatch_repository, worker.authorized_actors, dispatch_label),
            GitTaskWorkspace(worker.storage, git),
            workers,
            publication,
            wall_time,
        )

    if maintenance_repository is not None and local is not None:
        retention = AssignmentRetention(records, local, publication, wall_time)

    return ExecutionsComponentApplication(
        records, ResultReadback(publication, local, wall_time), execution, retention
    )
