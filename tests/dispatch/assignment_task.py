"""Deterministic task used by the controlled Forgejo/Actions verification."""

import argparse
import json
import os
import signal
import subprocess
import time
from pathlib import Path
from types import FrameType
from typing import cast

REPORT = "x" * (16 * 1024 - 1) + "é\n" + "Deterministic fixture report.\n"
MARKER = "changed by the deterministic task\n"


def git(checkout: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(checkout), *args], text=True, timeout=10
    ).strip()


def probe_access(file: Path) -> dict[str, bool]:
    results: dict[str, bool] = {}

    for operation, mode in (("read", "rb"), ("write", "rb+")):
        try:
            with file.open(mode):
                results[operation] = True
        except PermissionError:
            results[operation] = False

    return results


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode")
    parser.add_argument("invocations", type=Path)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--instructions", type=Path, required=True)
    parser.add_argument("--packet", type=Path, required=True)
    parser.add_argument("--probe-root", type=Path)
    inputs = parser.parse_args()
    checkout = cast(Path, inputs.checkout)
    instructions = cast(Path, inputs.instructions)
    packet = cast(Path, inputs.packet)
    invocations = cast(Path, inputs.invocations)
    mode = cast(str, inputs.mode)

    assert not {
        "HONEYFORGE_DISPATCH_CONFIG",
        "SSH_AUTH_SOCK",
        "GITHUB_TOKEN",
        "FORGEJO_TOKEN",
        "GIT_CONFIG_VALUE_0",
    }.intersection(os.environ)
    assert Path.cwd() == checkout
    marker = checkout / "marker.txt"
    parent = git(checkout, "rev-parse", "HEAD")
    trail: dict[str, object] = {
        "parent": parent,
        "checkout": str(checkout),
        "instructions": instructions.read_bytes().decode("utf-8"),
        "original_marker": marker.read_text(),
    }

    if mode == "isolated-child":
        probe_root = cast(Path, inputs.probe_root)
        trail["access"] = {
            "instructions": probe_access(instructions),
            "settings": probe_access(probe_root / "settings.json"),
            "database": probe_access(probe_root / "assignments.sqlite3"),
            "transfer_credential": probe_access(probe_root / "transfer-credential"),
            "private_git": probe_access(checkout.parent.parent / "source.git" / "HEAD"),
            "other_attempt": probe_access(probe_root / "private" / "other-attempt" / "marker"),
        }

    if mode in ("hang", "resist-stop", "resist-stop-descendant"):
        if mode == "resist-stop-descendant":
            child = os.fork()

            if child:
                os.waitpid(child, 0)
                return 99

        def stopped(_number: int, _frame: FrameType | None) -> None:
            invocations.with_name("stop-requested").touch()

            if mode == "hang":
                raise SystemExit(99)

        signal.signal(signal.SIGTERM, stopped)
        trail["pid"] = os.getpid()

        with invocations.open("a") as log:
            log.write(json.dumps(trail) + "\n")

        time.sleep(30)
        return 99

    if mode == "divergent":
        git(checkout, "checkout", "--orphan", "other-history")

    marker.write_text(MARKER)
    git(checkout, "add", "marker.txt")
    git(
        checkout,
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "commit",
        "-m",
        "Change the fixture marker",
    )
    trail["head"] = git(checkout, "rev-parse", "HEAD")

    with invocations.open("a") as log:
        log.write(json.dumps(trail) + "\n")

    report = packet / "report.md"
    report.write_text(REPORT)
    evidence = packet / "evidence"
    evidence.mkdir()

    for index in range(52):
        (evidence / f"{index:03d}.txt").write_text(f"evidence {index}\n")

    if mode == "symlink":
        (evidence / "escape").symlink_to(invocations)
    elif mode == "total":
        with (evidence / "too-large").open("wb") as file:
            file.truncate(20 * 1024 * 1024)
    elif mode == "count":
        for index in range(52, 256):
            (evidence / f"{index:03d}.txt").touch()
    elif mode == "report":
        report.write_text("a" * (256 * 1024 + 1))
    elif mode == "encoding":
        report.write_bytes(b"\xff")
    elif mode == "uncertain":
        return 99
    elif mode == "failed":
        return 10

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
