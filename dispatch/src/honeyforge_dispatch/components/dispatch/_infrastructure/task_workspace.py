import os
import signal
import stat
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from .._core.assignment_execution import AttemptInput, CollectedPacket, TaskStop
from .._core.assignment_records import DispatchUnavailable
from .git_results import ForgejoGit, git
from .result_archive import collect_archive


class GitTaskWorkspace:
    def __init__(
        self, root: Path, command: tuple[str, ...], remote: ForgejoGit
    ) -> None:
        self._root = root
        self._command = command
        self._remote = remote

    def _directory(self, attempt: AttemptInput) -> Path:
        return self._root / attempt.assignment_id

    def prepare(self, attempt: AttemptInput) -> None:
        directory = self._directory(attempt)
        pinned = attempt.submission.source_commit

        try:
            root = self._root.lstat()

            if (
                not stat.S_ISDIR(root.st_mode)
                or root.st_uid != os.geteuid()
                or root.st_mode & 0o077 != 0
            ):
                raise DispatchUnavailable("Task storage is not a private directory")

            directory.mkdir(mode=0o700)
            (directory / "worker").mkdir(mode=0o700)
            (directory / "worker" / "packet").mkdir(mode=0o700)
            (directory / "worker" / "home").mkdir(mode=0o700)
            (directory / "worker" / "instructions").write_bytes(
                attempt.submission.instructions.encode("utf-8")
            )
            bare = directory / "source.git"
            checkout = directory / "worker" / "checkout"
            bare.mkdir(mode=0o700)
            checkout.mkdir(mode=0o700)
        except OSError:
            raise DispatchUnavailable(
                "Private task data could not be prepared"
            ) from None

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
            raise DispatchUnavailable("Task checkout does not match the pinned commit")

    def invoke(
        self, attempt: AttemptInput, timeout: int, on_started: Callable[[], None]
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
        except (subprocess.TimeoutExpired, KeyboardInterrupt, DispatchUnavailable):
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

            # Even a terminated launcher cannot establish that its task stopped.
            return TaskStop(succeeded=False, confirmed=False)

        return TaskStop(succeeded=result == 0, confirmed=result in (0, 10))

    def source_head(self, attempt: AttemptInput) -> str | None:
        directory = self._directory(attempt)
        bare = directory / "source.git"
        checkout = directory / "worker" / "checkout"
        pinned = attempt.submission.source_commit

        for path in (checkout.parent, checkout, checkout / ".git"):
            try:
                if not stat.S_ISDIR(path.lstat().st_mode):
                    raise DispatchUnavailable("Task checkout is unsafe to collect")
            except OSError:
                raise DispatchUnavailable("Task checkout is unavailable") from None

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
            raise DispatchUnavailable("Result commit does not descend from the input")

        git("update-ref", "refs/heads/result", head, directory=bare)
        return head

    def collect_packet(self, attempt: AttemptInput) -> CollectedPacket:
        directory = self._directory(attempt)

        try:
            if not stat.S_ISDIR((directory / "worker").lstat().st_mode):
                raise DispatchUnavailable(
                    "Task packet parent is not an owned directory"
                )
        except OSError:
            raise DispatchUnavailable("Task packet is unavailable") from None

        return collect_archive(
            directory / "worker" / "packet", directory / "result.zip", attempt
        )

    def local_data(self, attempt: AttemptInput) -> tuple[bool, bool]:
        directory = self._directory(attempt)
        source = os.path.lexists(directory / "source.git")
        packet = os.path.lexists(directory / "worker" / "packet")
        return source, packet
