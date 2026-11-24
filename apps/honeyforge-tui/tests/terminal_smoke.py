"""Exercise the compiled TUI directly in a development PTY, not a runtime image."""

from __future__ import annotations

import base64
import fcntl
import json
import os
from pathlib import Path
import pty
import select
import signal
import struct
import subprocess
import termios
import time
from typing import TypedDict, cast


class Event(TypedDict, total=False):
    data: str
    resize: list[int]


class Screen(TypedDict):
    lines: list[str]
    rightCaps: list[int]
    buffer: str
    cursorVisible: bool


def exercise(scenario: str | None) -> dict[str, object]:
    root = Path(__file__).resolve().parents[3]
    master, slave = pty.openpty()
    baseline = termios.tcgetattr(slave)
    events: list[Event] = []
    frames: dict[str, Screen] = {}
    process: subprocess.Popen[bytes] | None = None

    def resize(columns: int, rows: int) -> None:
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))
        events.append({"resize": [columns, rows]})

        if process is not None:
            process.send_signal(signal.SIGWINCH)

    def capture(name: str, keys: bytes = b"", seconds: float = 0.3) -> str:
        if keys:
            os.write(master, keys)

        deadline = time.monotonic() + seconds

        while time.monotonic() < deadline:
            if select.select([master], [], [], max(0, min(0.05, deadline - time.monotonic())))[0]:
                try:
                    data = os.read(master, 65536)
                except OSError:
                    break

                if not data:
                    break

                events.append({"data": base64.b64encode(data).decode("ascii")})

        response = subprocess.run(
            ["node", "apps/honeyforge-tui/container/tests/screen.mjs"], cwd=root,
            input=json.dumps(events), text=True, capture_output=True,
            check=True, timeout=10,
        )

        value: object = json.loads(response.stdout)

        if not isinstance(value, dict):
            raise ValueError("Malformed terminal screen response")

        fields = cast(dict[str, object], value)

        if not isinstance(fields.get("lines"), list):
            raise ValueError("Malformed terminal screen response")

        frame = cast(Screen, value)
        frames[name] = frame
        return "\n".join(frame["lines"])

    try:
        resize(140, 30)
        args = ["node", "--experimental-ffi", "apps/honeyforge-tui/dist/main.js"]

        if scenario is not None:
            args.extend(["--scenario", scenario])

        process = subprocess.Popen(
            args, cwd=root, stdin=slave, stdout=slave, stderr=slave,
            env={**os.environ, "TERM": "xterm-256color"}, start_new_session=True,
        )

        initial = capture("initial", seconds=1)

        assert "FAKE" in initial and "q: quit" in initial, initial

        if scenario == "empty":
            assert "Inbox empty" in initial, initial
        else:
            assert "selected: question-1" in initial or scenario == "importance", initial
            assert "[u-]" in initial and "[s-]" not in initial, initial
            assert "庭園" in initial, initial
            assert len(set(frames["initial"]["rightCaps"])) == 1, frames["initial"]

            visited = capture("visited", b"j")
            assert "[s-]" in visited, visited

            actioned = capture("actioned", b"x")
            assert "[sA]" in actioned, actioned

            hidden = capture("hidden", b"f")
            assert "| hidden" in hidden and "[sA]" not in hidden, hidden

            restored = capture("shown", b"f")
            assert "[sA]" in restored, restored

            reversed_text = capture("reversed", b"jx")
            assert "[sA]" not in reversed_text and "[s-]" in reversed_text, reversed_text

            importance = capture("importance", b"g1")
            assert "Group importance: high" in importance, importance

            details = capture("details", b"\r")
            assert "| Details |" in details, details

            resize(64, 18)
            narrow = capture("narrow", seconds=0.5)
            assert "| compact |" in narrow and "Item:" in narrow, narrow

            resize(140, 30)
            wide = capture("wide", seconds=0.5)
            assert "side by side" in wide and "Group importance: high" in wide, wide

        os.write(master, b"q")
        assert process.wait(timeout=5) == 0
        capture("closed")

        assert frames["closed"]["buffer"] == "normal", frames["closed"]
        assert frames["closed"]["cursorVisible"], frames["closed"]
        assert termios.tcgetattr(slave) == baseline, "Development PTY was not restored"

        return {"scenario": scenario or "default", "frames": frames, "exitCode": 0, "ptyRestored": True}
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            process.wait(timeout=5)

        os.close(master)
        os.close(slave)


def main() -> None:
    results = [exercise(scenario) for scenario in (None, "initial", "empty", "live", "importance")]
    output = Path(__file__).resolve().parents[3] / "tests/output"

    output.mkdir(parents=True, exist_ok=True)
    (output / "development-terminal.json").write_text(json.dumps(results, indent=2) + "\n")
    print("Development PTY: default/explicit fake scenarios, visits, actioned/filter, importance, Unicode, resize, q and restoration passed.")


if __name__ == "__main__":
    main()
