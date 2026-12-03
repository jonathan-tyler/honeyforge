import hashlib
import io
import json
import os
import stat
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from .._core.assignment_execution import (
    PACKET_FILE_LIMIT,
    PACKET_LIMIT,
    REPORT_LIMIT,
    AttemptInput,
    CollectedPacket,
    PublishedPacket,
)
from .._core.assignment_records import DispatchUnavailable
from .._core.dispatch_contracts import PacketFile
from .workspace_retention import mark_owned

ARCHIVE_LIMIT = PACKET_LIMIT + 3 * 1024 * 1024
REPORT = "report.md"
RECEIPT = "receipt.json"
MEMBERS = "files/"
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
FILE_FLAGS = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW


def collect_archive(
    directory: Path, storage: Path, attempt: AttemptInput, token: str | None
) -> CollectedPacket:
    try:
        buffer = io.BytesIO()
        files = 0
        size = 0
        found_report = False

        with ZipFile(buffer, "w") as archive:
            root = os.open(directory, DIR_FLAGS)

            try:
                for parent, children, names, parent_fd in os.fwalk(
                    ".", dir_fd=root, follow_symlinks=False, onerror=_walk_error
                ):
                    for child in children:
                        info = os.stat(child, dir_fd=parent_fd, follow_symlinks=False)

                        if not stat.S_ISDIR(info.st_mode):
                            raise ValueError("Unsafe result directory")

                    for name in sorted(names):
                        path = str(Path(parent) / name)

                        if not _safe_path(path) or files >= PACKET_FILE_LIMIT:
                            raise ValueError("Unsafe or oversized result packet")

                        limit = PACKET_LIMIT - size

                        if path == REPORT:
                            limit = min(limit, REPORT_LIMIT)

                        content = _read_file(parent_fd, name, limit)

                        if path == REPORT:
                            content.decode("utf-8")
                            found_report = True

                        archive.writestr(MEMBERS + path, content)
                        files += 1
                        size += len(content)

                if not found_report:
                    raise ValueError("No report was collected")

                archive.writestr(RECEIPT, _receipt(attempt))
            finally:
                os.close(root)

        content = buffer.getvalue()

        if len(content) > ARCHIVE_LIMIT:
            raise ValueError("Result archive exceeds transport bound")

        identity = None

        with storage.open("xb") as saved:
            saved.write(content)

            if token is not None:
                try:
                    identity = mark_owned(saved.fileno(), token)
                except (AttributeError, OSError):
                    # Keep the packet available but do not authorize deleting this local archive.
                    pass
    except (OSError, ValueError, RecursionError):
        raise DispatchUnavailable("Result packet could not be safely collected") from None

    return CollectedPacket(hashlib.sha256(content).hexdigest(), content, files, identity)


def decode_archive(
    content: bytes, digest: str, location: str, attempt: AttemptInput
) -> PublishedPacket:
    if hashlib.sha256(content).hexdigest() != digest:
        raise DispatchUnavailable("Published packet digest does not match its receipt")

    try:
        with ZipFile(io.BytesIO(content)) as archive:
            expected_receipt = _receipt(attempt)
            members = archive.infolist()

            if len(members) > PACKET_FILE_LIMIT + 1:
                raise ValueError

            files: list[PacketFile] = []
            paths: set[str] = set()
            size = 0

            for member in members:
                name = member.filename
                kind = stat.S_IFMT(member.external_attr >> 16)

                if member.is_dir() or kind not in (0, stat.S_IFREG) or name in paths:
                    raise ValueError

                paths.add(name)

                if name == RECEIPT:
                    if (
                        member.file_size != len(expected_receipt)
                        or archive.read(member) != expected_receipt
                    ):
                        raise ValueError

                    continue

                path = name.removeprefix(MEMBERS)
                size += member.file_size

                if (
                    path == name
                    or not _safe_path(path)
                    or size > PACKET_LIMIT
                    or (path == REPORT and member.file_size > REPORT_LIMIT)
                ):
                    raise ValueError

                files.append(
                    PacketFile(path=path, size_bytes=member.file_size, artifact_location=location)
                )

            if RECEIPT not in paths or len(files) > PACKET_FILE_LIMIT:
                raise ValueError

            report = archive.read(MEMBERS + REPORT).decode("utf-8")
    except (BadZipFile, KeyError, ValueError, OSError, RuntimeError):
        raise DispatchUnavailable("Published packet receipt is unreadable") from None

    return PublishedPacket(location, report, tuple(sorted(files, key=lambda file: file.path)))


def _safe_path(path: str) -> bool:
    return (
        len(path.encode("utf-8")) <= 4096
        and not any(part in ("", ".", "..") for part in path.split("/"))
        and "\\" not in path
        and not any(ord(char) < 32 or ord(char) == 127 for char in path)
    )


def _read_file(parent: int, name: str, limit: int) -> bytes:
    entry = os.stat(name, dir_fd=parent, follow_symlinks=False)

    if not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1:
        raise ValueError("Result is not an owned regular file")

    descriptor = os.open(name, FILE_FLAGS, dir_fd=parent)

    with os.fdopen(descriptor, "rb") as file:
        info = os.fstat(file.fileno())

        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
            raise ValueError("Unsafe or oversized result file")

        data = file.read(limit + 1)

        if len(data) > limit or len(data) != info.st_size:
            raise ValueError("Result file did not stay within the collection bound")

        return data


def _walk_error(error: OSError) -> None:
    raise error


def _receipt(attempt: AttemptInput) -> bytes:
    return json.dumps(
        {
            "assignment_id": attempt.assignment_id,
            "source_id": attempt.submission.source_id,
            "source_commit": attempt.submission.source_commit,
        },
        sort_keys=True,
    ).encode("utf-8")
