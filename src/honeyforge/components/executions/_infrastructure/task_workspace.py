import os
import signal
import stat
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from uuid import uuid4

from .._core.attempt_records import ExecutionUnavailable, WorkspaceReceipt
from .._core.execute import CollectedPacket, TaskStop
from .._core.execution_contracts import ExecutionTarget
from .git_results import ForgejoGit, git
from .result_archive import collect_archive
from .workspace_retention import directory, file_identity, mark_owned


class GitTaskWorkspace:
    def __init__(self, root: Path, command: tuple[str, ...], remote: ForgejoGit) -> None:
        self._root = root
        self._command = command
        self._remote = remote

    def _directory(self, attempt: ExecutionTarget) -> Path:
        return self._root / attempt.assignment_id

    def prepare(self, attempt: ExecutionTarget, instructions: str) -> WorkspaceReceipt | None:
        run = self._directory(attempt)

        try:
            root = self._root.lstat()

            if (
                not stat.S_ISDIR(root.st_mode)
                or root.st_uid != os.geteuid()
                or root.st_mode & 0o077 != 0
            ):
                raise ExecutionUnavailable("Task storage is not a private directory")

            run.mkdir(mode=0o700)
            (run / "worker").mkdir(mode=0o700)
            (run / "worker" / "packet").mkdir(mode=0o700)
            (run / "worker" / "home").mkdir(mode=0o700)
            (run / "worker" / "instructions").write_bytes(instructions.encode("utf-8"))
            (run / "source.git").mkdir(mode=0o700)
            (run / "worker" / "checkout").mkdir(mode=0o700)
        except OSError:
            raise ExecutionUnavailable("Private task data could not be prepared") from None

        token = uuid4().hex

        try:
            with (
                directory(run) as attempt_dir,
                directory("worker", attempt_dir) as worker,
                directory("checkout", worker) as checkout,
                directory("source.git", attempt_dir) as source,
                directory("packet", worker) as packet,
            ):
                return WorkspaceReceipt(
                    token=token,
                    root=file_identity(root),
                    attempt=mark_owned(attempt_dir, token),
                    worker=mark_owned(worker, token),
                    checkout=mark_owned(checkout, token),
                    source=mark_owned(source, token),
                    packet=mark_owned(packet, token),
                )
        except (AttributeError, OSError):
            # A filesystem without ownership attributes can dispatch but cannot expire local data.
            return None

    def checkout(self, attempt: ExecutionTarget) -> None:
        run = self._directory(attempt)
        pinned = attempt.source_commit
        bare = run / "source.git"
        checkout = run / "worker" / "checkout"
        object_format = "sha256" if len(pinned) == 64 else "sha1"
        git(
            "init",
            "--quiet",
            "--bare",
            f"--object-format={object_format}",
            directory=bare,
        )
        self._remote.fetch(attempt, bare)
        git("init", "--quiet", f"--object-format={object_format}", directory=checkout)
        git(
            "fetch",
            "--quiet",
            "--no-tags",
            str(bare),
            "refs/heads/input",
            directory=checkout,
            local=True,
        )
        git("checkout", "--quiet", "--detach", pinned, directory=checkout)

        if git("rev-parse", "--verify", "HEAD", directory=checkout) != pinned:
            raise ExecutionUnavailable("Task checkout does not match the pinned commit")

    def invoke(
        self, attempt: ExecutionTarget, timeout: int, on_started: Callable[[], None]
    ) -> TaskStop:
        worker = self._directory(attempt) / "worker"

        try:
            process = subprocess.Popen(
                [
                    *self._command,
                    "--checkout",
                    str(worker / "checkout"),
                    "--instructions",
                    str(worker / "instructions"),
                    "--packet",
                    str(worker / "packet"),
                ],
                cwd=worker / "checkout",
                env={
                    "PATH": "/usr/bin:/bin",
                    "LANG": "C.UTF-8",
                    "HOME": str(worker / "home"),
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

            # Even a terminated launcher cannot establish that its task stopped.
            return TaskStop(succeeded=False, confirmed=False)

        return TaskStop(succeeded=result == 0, confirmed=result in (0, 10))

    def source_head(self, attempt: ExecutionTarget) -> str | None:
        directory = self._directory(attempt)
        bare = directory / "source.git"
        checkout = directory / "worker" / "checkout"
        pinned = attempt.source_commit

        for path in (checkout.parent, checkout, checkout / ".git"):
            try:
                if not stat.S_ISDIR(path.lstat().st_mode):
                    raise ExecutionUnavailable("Task checkout is unsafe to collect")
            except OSError:
                raise ExecutionUnavailable("Task checkout is unavailable") from None

        git(
            "fetch",
            "--quiet",
            "--no-tags",
            "--no-recurse-submodules",
            str(checkout),
            "HEAD",
            directory=bare,
            local=True,
        )
        head = git("rev-parse", "--verify", "FETCH_HEAD^{commit}", directory=bare)

        if head == pinned:
            return None

        # Inspect from the private Git repository, not from the task's Git config.
        ancestors = git("merge-base", head, pinned, directory=bare, allow_failure=True)

        if ancestors != pinned:
            raise ExecutionUnavailable("Result commit does not descend from the input")

        git("update-ref", "refs/heads/result", head, directory=bare)
        return head

    def collect_packet(
        self, attempt: ExecutionTarget, receipt: WorkspaceReceipt | None
    ) -> CollectedPacket:
        run = self._directory(attempt)

        try:
            if not stat.S_ISDIR((run / "worker").lstat().st_mode):
                raise ExecutionUnavailable("Task packet parent is not an owned directory")
        except OSError:
            raise ExecutionUnavailable("Task packet is unavailable") from None

        return collect_archive(
            run / "worker" / "packet",
            run / "result.zip",
            attempt,
            receipt.token if receipt is not None else None,
        )
