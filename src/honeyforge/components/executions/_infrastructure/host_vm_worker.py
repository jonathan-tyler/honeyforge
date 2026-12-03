import os
import signal
import subprocess
import time
from collections.abc import Callable

from .._core.attempt_records import ExecutionUnavailable
from .._core.execute import TaskStop, WorkerWorkspace


class HostVmWorker:
    """Connect a workspace to the fixed, trusted isolation launcher."""

    def __init__(self, command: tuple[str, ...]) -> None:
        self._command = command

    def run(
        self, workspace: WorkerWorkspace, timeout: int, on_started: Callable[[], None]
    ) -> TaskStop:
        try:
            process = subprocess.Popen(
                [
                    *self._command,
                    "--checkout",
                    workspace.checkout,
                    "--instructions",
                    workspace.instructions,
                    "--packet",
                    workspace.packet,
                ],
                cwd=workspace.checkout,
                env={
                    "PATH": "/usr/bin:/bin",
                    "LANG": "C.UTF-8",
                    "HOME": workspace.home,
                },
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError:
            return TaskStop(succeeded=False, confirmed=False)

        deadline = time.monotonic() + timeout

        try:
            on_started()
            result = process.wait(timeout=max(0, deadline - time.monotonic()))
        except (subprocess.TimeoutExpired, KeyboardInterrupt, ExecutionUnavailable):
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

            # Losing the launcher or requesting cancellation is not a stop attestation.
            return TaskStop(succeeded=False, confirmed=False)

        return TaskStop(succeeded=result == 0, confirmed=result in (0, 10))
