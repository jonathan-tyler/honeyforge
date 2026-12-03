import os
import re
import shutil
import stat
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from .._core.assignment_records import Attempt, FileIdentity
from .._core.assignment_retention import CopyState, LocalOutput

DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
OWNERSHIP_ATTRIBUTE = "user.honeyforge.dispatch"


def file_identity(info: os.stat_result) -> FileIdentity:
    return info.st_dev, info.st_ino


def mark_owned(descriptor: int, token: str) -> FileIdentity:
    os.setxattr(descriptor, OWNERSHIP_ATTRIBUTE, token.encode("ascii"))
    return file_identity(os.fstat(descriptor))


@contextmanager
def directory(name: str | Path, parent: int | None = None) -> Generator[int]:
    descriptor = os.open(name, DIRECTORY_FLAGS, dir_fd=parent)

    try:
        yield descriptor
    finally:
        os.close(descriptor)


def _check_owner(descriptor: int, expected: FileIdentity, token: str | None = None) -> None:
    info = os.fstat(descriptor)

    if (
        file_identity(info) != expected
        or info.st_uid != os.geteuid()
        or (
            token is not None
            and os.getxattr(descriptor, OWNERSHIP_ATTRIBUTE) != token.encode("ascii")
        )
    ):
        raise OSError("Workspace ownership could not be verified")


def _check_no_mounts(parent: int, name: str) -> None:
    target = Path(os.readlink(f"/proc/self/fd/{parent}")) / name

    for row in Path("/proc/self/mountinfo").read_text(encoding="utf-8").splitlines():
        field = row.split()[4]
        mount = Path(re.sub(r"\\([0-7]{3})", lambda match: chr(int(match[1], 8)), field))

        if mount.is_relative_to(target):
            raise OSError("Workspace contains a mount")


def _copy(
    parent: int,
    name: str,
    expected: FileIdentity | None,
    token: str,
    remove: bool,
    *,
    regular_file: bool = False,
) -> CopyState:
    try:
        info = os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return "absent"
    except OSError:
        return "unknown"

    right_type = stat.S_ISREG(info.st_mode) if regular_file else stat.S_ISDIR(info.st_mode)

    if expected is None or not right_type or (regular_file and info.st_nlink != 1):
        return "unknown"

    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK if regular_file else DIRECTORY_FLAGS
        descriptor = os.open(name, flags, dir_fd=parent)

        try:
            _check_owner(descriptor, expected, token)

            if not remove:
                return "present"

            _check_no_mounts(parent, name)

            if file_identity(os.stat(name, dir_fd=parent, follow_symlinks=False)) != expected:
                return "unknown"

            if regular_file:
                os.unlink(name, dir_fd=parent)
            elif shutil.rmtree.avoids_symlink_attacks:
                shutil.rmtree(name, dir_fd=parent)
            else:
                return "present"
        finally:
            os.close(descriptor)
    except OSError:
        # A removal can fail partway through; verify the remaining top-level copy.
        return (
            _copy(parent, name, expected, token, False, regular_file=regular_file)
            if remove
            else "unknown"
        )

    return _copy(parent, name, expected, token, False, regular_file=regular_file)


def _combined(*copies: CopyState) -> CopyState:
    if "present" in copies:
        return "present"

    return "unknown" if "unknown" in copies else "absent"


class FileWorkspaceRetention:
    def __init__(self, root: Path) -> None:
        self._root = root

    def local_copy(self, attempt: Attempt, output: LocalOutput) -> CopyState:
        return self._observe(attempt, output, remove=False)

    def expire_local_copy(self, attempt: Attempt, output: LocalOutput) -> CopyState:
        return self._observe(attempt, output, remove=True)

    def _observe(self, attempt: Attempt, output: LocalOutput, *, remove: bool) -> CopyState:
        receipt = attempt.workspace

        if receipt is None or not re.fullmatch(r"[a-f0-9]{32}", attempt.assignment_id):
            return "unknown"

        token = receipt.token

        try:
            with directory(self._root) as root:
                _check_owner(root, receipt.root)

                if os.fstat(root).st_mode & 0o077:
                    return "unknown"

                with (
                    directory(attempt.assignment_id, root) as run,
                    directory("worker", run) as worker,
                ):
                    _check_owner(run, receipt.attempt, token)
                    _check_owner(worker, receipt.worker, token)

                    if (os.fstat(run).st_mode | os.fstat(worker).st_mode) & 0o077:
                        return "unknown"

                    if output == "source":
                        return _combined(
                            _copy(worker, "checkout", receipt.checkout, token, remove),
                            _copy(run, "source.git", receipt.source, token, remove),
                        )

                    return _combined(
                        _copy(worker, "packet", receipt.packet, token, remove),
                        _copy(
                            run,
                            "result.zip",
                            attempt.packet_archive,
                            token,
                            remove,
                            regular_file=True,
                        ),
                    )
        except (OSError, IndexError, UnicodeError):
            return "unknown"
