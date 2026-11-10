"""Synthetic read-only planning-data proof through the packaged native runtime."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
from pathlib import Path
import pty
import re
import signal
import struct
import subprocess
import tempfile
import termios
import time

from runtime_smoke import Event, Screen, command, drain, screen


LONG_NAME = "Orchard 水 café é 😀 " + "Long planning name 庭園 / " * 35 + "NAME-END"


def planning_files(directory: Path, scenario: str) -> dict[str, str]:
    files = {} if scenario == "empty" else {
        "deliverables/prd01-orchard/prd01-orchard.md": f"---\nstatus: accepted\ntitle: '{LONG_NAME}'\n---\n# prd01 - Orchard\n",
        "deliverables/prd01-orchard/tickets/tkt01-seed.md": "---\nstatus: done\n---\n# tkt01 - Seed\n",
        "deliverables/prd01-orchard/assignments/tkt01-renamed/asn01-plant.md": "# asn01 - Plant 水\n\nStatus: complete\n",
        "deliverables/prd02-forest/prd02-forest.md": "# prd02 - Forest\n",
        "deliverables/prd02-forest/tickets/tkt01-seed.md": "---\nstatus: native-custom\n---\n# tkt01 - Seed again\n",
        "wayfinding/map01-river/map01-river.md": "---\nid: map01\ntitle: River\nstatus: exploring\n---\n",
        "wayfinding/map01-river/decisions/dec01-cross.md": "---\nid: dec01\nstatus: waiting\n---\n# dec01 - Cross\n",
        "STATE.md": "---\nstatus: [malformed excluded]\n---\n",
    }

    if scenario == "error":
        files["deliverables/prd01-orchard/tickets/tkt01-seed.md"] = "---\nstatus: [malformed]\n---\nPRIVATE-BODY"
    elif scenario == "safe":
        files = {"deliverables/prd01-orchard/prd01-orchard.md": "---\nstatus: \"active\\u001b[2J\"\ntitle: \"Safe\\u001b]2;UNSAFE-TITLE\\u0007 水\"\n---\n"}

    for locator, content in files.items():
        path = directory / locator
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        path.chmod(0o444)

    return {locator: hashlib.sha256(content.encode()).hexdigest() for locator, content in files.items()}


def exercise_planning(image: str, dev: str, workspace: str, scenario: str, exit_method: str) -> dict[str, object]:
    output = Path("tests/output")
    output.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="planning-data-", dir=output.resolve()) as temporary:
        data = Path(temporary)
        data.chmod(0o755)
        before = planning_files(data, scenario)
        container = command("podman", "create", "-it", "--env", "TERM=xterm-256color",
                            "--mount", f"type=bind,source={data},target=/planning-data,ro=true",
                            image, "--view", "planning", "--planning-source", "/planning-data")
        master, slave = pty.openpty()
        baseline = termios.tcgetattr(slave)
        events: list[Event] = [{"resize": [140, 30]}]
        frames: dict[str, Screen] = {}
        process: subprocess.Popen[bytes] | None = None

        def capture(name: str, keys: bytes = b"") -> Screen:
            if keys:
                os.write(master, keys)

            drain(master, events, 0.4)
            frame = screen(dev, workspace, events)
            frames[name] = frame
            return frame

        def text(frame: Screen) -> str:
            return "\n".join(frame["lines"])

        def resize(columns: int, rows: int, name: str) -> Screen:
            assert process is not None
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))
            events.append({"resize": [columns, rows]})
            os.kill(process.pid, signal.SIGWINCH)
            drain(master, events, 1)
            return capture(name)

        def read_complete(name: str) -> str:
            frame = capture(f"{name}-start", b"\rg")
            lines: dict[int, str] = {}

            for page in range(100):
                position = re.search(r"details (\d+)-(\d+)/(\d+)", text(frame))
                assert position is not None, frame
                start, end, total = map(int, position.groups())

                for offset, line in enumerate(frame["lines"][4:-2][:end - start + 1]):
                    lines[start + offset] = line

                if end == total:
                    assert len(lines) == total, (len(lines), total)
                    return "".join("".join(lines[index].split()) for index in range(1, total + 1))

                frame = capture(f"{name}-page-{page}", b"\x04")

            raise AssertionError("Planning details did not reach the end")

        try:
            assert command("podman", "inspect", "--format", "{{len .Mounts}} {{(index .Mounts 0).Destination}} {{(index .Mounts 0).RW}}", container) == "1 /planning-data false"
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 140, 0, 0))
            process = subprocess.Popen(["podman", "start", "--attach", "--interactive", container],
                                       stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
            deadline = time.monotonic() + 30

            while True:
                initial = capture("initial")

                if "honeyforge / planning" in text(initial):
                    break

                assert process.poll() is None, initial
                assert time.monotonic() < deadline, initial

            assert "/planning-data" in text(initial), initial

            if scenario == "empty":
                assert "Source empty" in text(initial) and "Observed:" in text(initial), initial
            elif scenario == "error":
                assert "Load failed" in text(initial) and "status must be a scalar string" in text(initial), initial
                assert "PRIVATE-BODY" not in text(initial) and "Orchard" not in text(initial), initial
                complete = read_complete("error-reading")
                assert "statusmustbeascalarstring" in complete and "tkt01-seed.md" in complete, complete
                assert "PRIVATE-BODY" not in complete, complete
            elif scenario == "safe":
                complete = read_complete("safe-reading")
                assert r"\u{1b}]2;UNSAFE-TITLE\u{7}" in complete, complete
                assert r"active\u{1b}[2J" in complete, complete
                assert "honeyforge / planning" in text(capture("safe-still-visible")), frames
            else:
                assert "prd01" in text(initial) and "tkt01" in text(initial) and "map01" in text(initial) and "dec01" in text(initial), initial
                assert "asn01" not in text(initial), initial
                assert "accepted" in text(initial) and "done" in text(initial) and "exploring" in text(initial), initial
                assert "Observed:" in text(initial) and "Not recorded" in text(initial), initial
                complete = read_complete("wide-reading")
                assert "".join(LONG_NAME.split()) in complete, complete
                assert "ID:prd01" in complete and "Status:accepted" in complete and "Source:/planning-data" in complete, complete
                assert "Locator:deliverables/prd01-orchard/prd01-orchard.md" in complete, complete
                back = capture("back", b"\x1b")
                assert back["lines"][4:-2] == initial["lines"][4:-2], (initial, back)
                ticket = capture("enter-first-child", b"l")
                assert "> tkt01" in text(ticket), ticket
                up = capture("arrow-up", b"\x1b[A")
                assert "> prd01" in text(up), up
                down = capture("arrow-down", b"\x1b[B")
                assert "> tkt01" in text(down), down
                capture("vim-up", b"k")
                capture("vim-down", b"j")
                expanded = capture("expand-ticket", b"\x1b[C")
                assert "asn01" in text(expanded), expanded
                child = capture("enter-assignment", b"l")
                assert "> asn01" in text(child) and "Not recorded" in text(child), child
                details = read_complete("assignment-reading")
                assert "ID:asn01" in details and "Plant水" in details and "Status:Notrecorded" in details, details
                capture("back-from-assignment", b"\x1b")
                parent = capture("move-parent", b"\x1b[D")
                assert "> tkt01" in text(parent), parent
                collapsed = capture("collapse-ticket", b"h")
                assert "asn01" not in text(collapsed) and "> tkt01" in text(collapsed), collapsed
                capture("select-next-root", b"j")
                repeated = capture("select-repeated-ticket", b"j")
                assert "> tkt01" in text(repeated), repeated
                narrow = resize(64, 18, "narrow-selected")
                assert "> tkt01" in text(narrow), narrow
                details = read_complete("repeated-reading")
                assert "Name:Seedagain" in details and "Status:native-custom" in details, details
                assert "prd02-forest/tickets/tkt01-seed.md" in details, details
                capture("back-repeated", b"\x1b")
                capture("first-root", b"g")
                complete = read_complete("narrow-long-reading")
                assert "".join(LONG_NAME.split()) in complete, complete
                capture("detail-bottom", b"G")
                top = capture("detail-top", b"g")
                assert "ID: prd01" in text(top), top
                resize(20, 6, "too-small")
                assert "Enlarge terminal" in text(frames["too-small"]), frames["too-small"]
                restored = resize(140, 30, "wide-again")
                assert "ID: prd01" in text(restored) and "Details" in text(restored), restored

            if exit_method == "q":
                os.write(master, b"q")
            elif exit_method == "ctrl-c":
                os.write(master, b"\x03")
            else:
                command("podman", "kill", "--signal", exit_method, container)

            deadline = time.monotonic() + 15

            while process.poll() is None and time.monotonic() < deadline:
                drain(master, events, 0.1)

            assert process.wait(timeout=2) == 0
            drain(master, events, 0.2)
            final = screen(dev, workspace, events)
            assert command("podman", "inspect", "--format", "{{.State.ExitCode}}", container) == "0"
            assert final["buffer"] == "normal" and final["cursorVisible"], final
            assert final["modes"]["bracketedPasteMode"] is False and final["modes"]["mouseTrackingMode"] == "none", final
            assert termios.tcgetattr(slave) == baseline, "Planning host PTY not restored"
            after = {str(path.relative_to(data)): hashlib.sha256(path.read_bytes()).hexdigest() for path in data.rglob("*") if path.is_file()}
            assert before == after, "Selected planning source changed"

            return {"scenario": scenario, "exit": exit_method, "container": container, "mount": "only /planning-data, read-only", "sourceUnchanged": True, "frames": frames, "restored": final, "hostPtyRestored": True}
        except BaseException:
            output = Path("tests/output")
            output.mkdir(parents=True, exist_ok=True)
            (output / "planning-runtime-failure.json").write_text(json.dumps({"image": image, "scenario": scenario, "frames": frames, "events": events}, indent=2) + "\n")
            raise
        finally:
            try:
                if process is not None and process.poll() is None:
                    subprocess.run(["podman", "stop", "--time", "2", container], check=False, capture_output=True, timeout=15)

                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
            finally:
                try:
                    command("podman", "rm", "--force", container)
                finally:
                    os.close(master)
                    os.close(slave)
