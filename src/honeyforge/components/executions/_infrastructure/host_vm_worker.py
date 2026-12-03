import os
import signal
import subprocess
import time
from collections.abc import Callable

from .._core.attempt_records import ExecutionUnavailable
from .._core.execute import TaskStop, WorkerWorkspace

STOP_GRACE_SECONDS = 2
REAP_TIMEOUT_SECONDS = 2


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
            self._stop(process)
            # Even successful forced cleanup cannot attest that every worker descendant stopped.
            return TaskStop(succeeded=False, confirmed=False)

        return TaskStop(succeeded=result == 0, confirmed=result in (0, 10))

    @staticmethod
    def _stop(process: subprocess.Popen[bytes]) -> None:
        # Keep a waitable leader until the last group signal so its process ID
        # cannot be reused to address a different group. If already reaped, do not signal it.
        options = os.WEXITED | os.WNOWAIT | os.WNOHANG

        try:
            exited = os.waitid(os.P_PID, process.pid, options)
            os.killpg(process.pid, signal.SIGTERM)
            deadline = time.monotonic() + STOP_GRACE_SECONDS

            while exited is None and (remaining := deadline - time.monotonic()) > 0:
                time.sleep(min(remaining, 0.05))
                exited = os.waitid(os.P_PID, process.pid, options)

            # Descendants can remain in the group after the launcher exits.
            os.killpg(process.pid, signal.SIGKILL)
        except (ChildProcessError, PermissionError, ProcessLookupError):
            pass

        try:
            process.wait(timeout=REAP_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            pass
