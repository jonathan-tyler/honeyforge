import os
import signal
import subprocess
import time

STOP_GRACE_SECONDS = 2
REAP_TIMEOUT_SECONDS = 2


def stop_group(process: subprocess.Popen[bytes]) -> None:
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
