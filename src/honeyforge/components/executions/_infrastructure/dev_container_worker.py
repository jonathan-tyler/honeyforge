import os
import re
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, Field, TypeAdapter

from .._core.attempt_records import ExecutionUnavailable
from .._core.execute import TaskStop, WorkerWorkspace
from .process_group import stop_group

CHECKOUT = "/workspaces/task"
INSTRUCTIONS = "/run/dispatch/instructions"
PACKET = "/run/dispatch/packet"
HOME = "/run/dispatch/home"
ATTEMPT_LABEL = "honeyforge.dispatch.launch"
WORKSPACE_LABEL = "devcontainer.local_folder"
ENGINE_TIMEOUT = 8
CONTAINER_ID = re.compile(r"[a-f0-9]{64}")
ENGINE_BINDS = {
    "/dev/shm": "shm",
    "/etc/hostname": "hostname",
    "/etc/hosts": "hosts",
    "/etc/resolv.conf": "resolv.conf",
    "/run/.containerenv": ".containerenv",
}
SYSTEM_MOUNTS = {
    "/proc": "proc",
    "/dev": "tmpfs",
    "/sys": "sysfs",
    "/dev/pts": "devpts",
    "/dev/mqueue": "mqueue",
    "/sys/fs/cgroup": "cgroup",
}


class LaunchReply(BaseModel):
    outcome: str
    container_id: str = Field(alias="containerId")
    workspace: str = Field(alias="remoteWorkspaceFolder")


class ContainerState(BaseModel):
    status: str = Field(alias="Status")
    running: bool = Field(alias="Running", strict=True)
    pid: int = Field(alias="Pid", strict=True)


class ContainerConfig(BaseModel):
    labels: dict[str, str] = Field(alias="Labels")


class RestartPolicy(BaseModel):
    name: str = Field(alias="Name")


class HostConfig(BaseModel):
    privileged: bool = Field(alias="Privileged", strict=True)
    restart_policy: RestartPolicy = Field(alias="RestartPolicy")


class ContainerInspection(BaseModel):
    identity: str = Field(alias="Id")
    config: ContainerConfig = Field(alias="Config")
    state: ContainerState = Field(alias="State")
    oci_config: Path = Field(alias="OCIConfigPath")
    host_config: HostConfig = Field(alias="HostConfig")


class Mount(BaseModel):
    source: str
    destination: str
    type: str
    options: list[str] = Field(default_factory=list[str])


class Namespace(BaseModel):
    type: str
    path: str | None = None


class LinuxSpec(BaseModel):
    namespaces: list[Namespace]
    devices: list[dict[str, object]] = Field(default_factory=list[dict[str, object]])


class ContainerProcess(BaseModel):
    no_new_privileges: bool = Field(alias="noNewPrivileges", strict=True)


class ContainerSpec(BaseModel):
    mounts: list[Mount]
    linux: LinuxSpec
    process: ContainerProcess


class DevContainerWorker:
    """Enter an operator-owned Dev Container with only the attempt's worker paths."""

    def __init__(self, cli: Path, podman: Path, config: Path, command: tuple[str, ...]) -> None:
        self._cli = cli
        self._podman = podman
        self._config = config
        self._command = command

    def available(self) -> bool:
        if not self._config.is_file() or not os.access(self._config, os.R_OK):
            return False

        if not all(
            tool.is_file() and os.access(tool, os.X_OK) for tool in (self._cli, self._podman)
        ):
            return False

        try:
            result = self._engine("info", "--format", "{{.Host.Security.Rootless}}")
        except (OSError, subprocess.SubprocessError):
            return False

        return result.returncode == 0 and result.stdout.strip() == b"true"

    def run(
        self, workspace: WorkerWorkspace, timeout: int, on_started: Callable[[], None]
    ) -> TaskStop:
        deadline = time.monotonic() + timeout
        launch = f"{ATTEMPT_LABEL}={uuid4().hex}"
        checkout = str(Path(workspace.checkout).resolve())
        started = False
        exit_code = None

        def record_entry() -> None:
            nonlocal started
            on_started()
            started = True

        try:
            container = self._launch(checkout, launch, deadline)

            if container is not None and self._confined(container, workspace):
                arguments = self._devcontainer("exec", checkout) + (
                    "--container-id",
                    container.identity,
                    "--default-user-env-probe",
                    "none",
                    "--remote-env",
                    f"HOME={HOME}",
                    "--",
                    *self._command,
                    "--checkout",
                    CHECKOUT,
                    "--instructions",
                    INSTRUCTIONS,
                    "--packet",
                    PACKET,
                )

                exit_code = self._call(
                    arguments, deadline - time.monotonic(), on_spawned=record_entry
                ).returncode
        except (
            OSError,
            ValueError,
            subprocess.SubprocessError,
            KeyboardInterrupt,
            ExecutionUnavailable,
        ):
            pass
        finally:
            stopped = self._stop_owned(launch, checkout)

        completed = started and exit_code in (0, 10)

        return TaskStop(
            succeeded=completed and exit_code == 0,
            confirmed=started and stopped,
            collectable=completed,
        )

    def _devcontainer(self, operation: str, checkout: str) -> tuple[str, ...]:
        return (
            str(self._cli),
            operation,
            "--workspace-folder",
            checkout,
            "--config",
            str(self._config),
            "--docker-path",
            str(self._podman),
        )

    def _launch(self, checkout: str, launch: str, deadline: float) -> ContainerInspection | None:
        arguments = self._devcontainer("up", checkout) + (
            "--id-label",
            f"{WORKSPACE_LABEL}={checkout}",
            "--id-label",
            launch,
            "--skip-post-create",
            "--update-remote-user-uid-default",
            "never",
        )

        result = self._call(arguments, deadline - time.monotonic(), capture=True)

        if result.returncode != 0:
            return None

        reply = LaunchReply.model_validate_json(result.stdout)

        if reply.outcome != "success" or reply.workspace != CHECKOUT:
            return None

        container = self._owned(launch, checkout)

        if container is None or container.identity != reply.container_id:
            return None

        return (
            container if container.state.running and container.state.status == "running" else None
        )

    def _owned(self, launch: str, checkout: str) -> ContainerInspection | None:
        result = self._engine(
            "ps", "--all", "--no-trunc", "--filter", f"label={launch}", "--format", "{{.ID}}"
        )

        if result.returncode != 0:
            return None

        identities = result.stdout.decode().split()

        if len(identities) != 1 or CONTAINER_ID.fullmatch(identities[0]) is None:
            return None

        return self._inspect(identities[0], launch, checkout)

    def _inspect(self, identity: str, launch: str, checkout: str) -> ContainerInspection | None:
        result = self._engine("container", "inspect", identity)

        if result.returncode != 0:
            return None

        entries = TypeAdapter(list[ContainerInspection]).validate_json(result.stdout)

        if len(entries) != 1:
            return None

        container = entries[0]
        _, _, launch_value = launch.partition("=")

        if (
            container.identity != identity
            or container.config.labels.get(ATTEMPT_LABEL) != launch_value
            or container.config.labels.get(WORKSPACE_LABEL) != checkout
        ):
            return None

        return container

    def _confined(self, container: ContainerInspection, workspace: WorkerWorkspace) -> bool:
        config = container.oci_config

        if not config.is_absolute() or config.parts[-3:] != (
            container.identity,
            "userdata",
            "config.json",
        ):
            return False

        spec = ContainerSpec.model_validate_json(config.read_bytes())
        namespaces = {item.type for item in spec.linux.namespaces if not item.path}

        if (
            container.host_config.privileged
            or container.host_config.restart_policy.name not in ("no", "")
            or spec.linux.devices
            or not spec.process.no_new_privileges
            or not {"mount", "pid", "ipc", "network"} <= namespaces
        ):
            return False

        expected = {
            CHECKOUT: (workspace.checkout, False),
            INSTRUCTIONS: (workspace.instructions, True),
            PACKET: (workspace.packet, False),
            HOME: (workspace.home, False),
        }

        for mount in spec.mounts:
            if mount.destination in expected:
                source, readonly = expected.pop(mount.destination)

                if (
                    mount.type not in ("bind", "none")
                    or os.path.normpath(mount.source) != str(Path(source).resolve())
                    or ("ro" in mount.options) != readonly
                    or (readonly and "rw" in mount.options)
                    or not {"private", "rprivate"}.intersection(mount.options)
                ):
                    return False

                continue

            if SYSTEM_MOUNTS.get(mount.destination) == mount.type:
                continue

            engine_file = ENGINE_BINDS.get(mount.destination)

            if engine_file is None or Path(mount.source).parts[-3:] != (
                container.identity,
                "userdata",
                engine_file,
            ):
                return False

        return not expected

    def _stop_owned(self, launch: str, checkout: str) -> bool:
        try:
            before = self._owned(launch, checkout)

            if before is None:
                return False

            if before.state.running:
                self._engine("stop", "--time", "2", before.identity)

            after = self._inspect(before.identity, launch, checkout)
        except (OSError, ValueError, subprocess.SubprocessError, KeyboardInterrupt):
            return False

        return (
            after is not None
            and not after.state.running
            and after.state.pid == 0
            and after.state.status in ("exited", "stopped")
        )

    def _engine(self, *arguments: str) -> subprocess.CompletedProcess[bytes]:
        return self._call(
            (str(self._podman), "--remote=false", *arguments), ENGINE_TIMEOUT, capture=True
        )

    def _call(
        self,
        arguments: tuple[str, ...],
        timeout: float,
        *,
        capture: bool = False,
        on_spawned: Callable[[], None] | None = None,
    ) -> subprocess.CompletedProcess[bytes]:
        if timeout <= 0:
            raise subprocess.TimeoutExpired(arguments, timeout)

        environment = {"PATH": f"{self._cli.parent}:/usr/bin:/bin", "LANG": "C.UTF-8"}

        for name in ("HOME", "XDG_RUNTIME_DIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
            if name in os.environ:
                environment[name] = os.environ[name]

        process = subprocess.Popen(
            arguments,
            cwd=self._config.parent,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )

        try:
            if on_spawned is not None:
                on_spawned()

            stdout, _ = process.communicate(timeout=timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt, ExecutionUnavailable):
            stop_group(process)
            raise

        return subprocess.CompletedProcess(arguments, process.returncode, stdout or b"")
