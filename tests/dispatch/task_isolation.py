"""Linux isolation for the synthetic task only, not an operator launcher."""

import argparse
import ctypes
import os
import subprocess
import sys
from functools import partial
from pathlib import Path
from typing import cast

CREATE_RULESET = 444
ADD_RULE = 445
RESTRICT_SELF = 446

EXECUTE = 1 << 0
READ_FILE = 1 << 2
READ_DIR = 1 << 3
READ = READ_FILE | READ_DIR | EXECUTE
FILESYSTEM = (1 << 16) - 1


class Ruleset(ctypes.Structure):
    _fields_ = [
        ("filesystem", ctypes.c_uint64),
        ("network", ctypes.c_uint64),
        ("scoped", ctypes.c_uint64),
    ]


class PathRule(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("access", ctypes.c_uint64), ("parent", ctypes.c_int32)]


def restrict_task(
    checkout: Path, instructions: Path, packet: Path, home: Path, script: Path
) -> None:
    libc = ctypes.CDLL(None, use_errno=True)

    def checked(result: int) -> int:
        if result < 0:
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error))

        return result

    # Require filesystem, TCP, signal, and abstract Unix socket restrictions.
    if checked(libc.syscall(CREATE_RULESET, None, 0, 1)) < 6:
        raise RuntimeError("The synthetic isolation check requires Linux Landlock ABI 6 or later")

    rules = Ruleset(FILESYSTEM, 3, 3)
    ruleset = checked(libc.syscall(CREATE_RULESET, ctypes.byref(rules), ctypes.sizeof(rules), 0))

    try:
        for path, access in (
            (Path("/usr"), READ),
            (Path("/etc/ld.so.cache"), READ_FILE),
            (Path("/dev/null"), READ_FILE | (1 << 1)),
            (script, READ_FILE),
            (instructions, READ_FILE),
            (checkout, FILESYSTEM),
            (packet, FILESYSTEM),
            (home, FILESYSTEM),
        ):
            if path == Path("/etc/ld.so.cache") and not path.exists():
                continue

            descriptor = os.open(path, os.O_PATH | os.O_CLOEXEC)

            try:
                rule = PathRule(access, descriptor)
                checked(libc.syscall(ADD_RULE, ruleset, 1, ctypes.byref(rule), 0))
            finally:
                os.close(descriptor)

        checked(libc.prctl(38, 1, 0, 0, 0))  # PR_SET_NO_NEW_PRIVS
        checked(libc.syscall(RESTRICT_SELF, ruleset, 0))
    finally:
        os.close(ruleset)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("task", type=Path)
    parser.add_argument("invocations", type=Path)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--instructions", type=Path, required=True)
    parser.add_argument("--packet", type=Path, required=True)
    inputs = parser.parse_args()

    script = cast(Path, inputs.task).resolve()
    invocations = cast(Path, inputs.invocations)
    checkout = cast(Path, inputs.checkout)
    instructions = cast(Path, inputs.instructions)
    packet = cast(Path, inputs.packet)
    child_log = packet / "isolation.jsonl"
    environment = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1"}

    child = subprocess.run(
        [
            str(Path(sys.executable).resolve()),
            str(script),
            "isolated-child",
            str(child_log),
            "--checkout",
            str(checkout),
            "--instructions",
            str(instructions),
            "--packet",
            str(packet),
            "--probe-root",
            str(invocations.parent),
        ],
        env=environment,
        preexec_fn=partial(
            restrict_task, checkout, instructions, packet, Path(environment["HOME"]), script
        ),
        check=False,
        timeout=15,
    )

    if child.returncode == 0:
        with invocations.open("ab") as log:
            log.write(child_log.read_bytes())

    return child.returncode


if __name__ == "__main__":
    raise SystemExit(main())
