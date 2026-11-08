"""Host-only OCI/PTY verification; application and screen parsing stay in containers."""

from __future__ import annotations

import argparse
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
import tarfile
import termios
import time
from types import FrameType
from typing import TypedDict, cast


class Screen(TypedDict):
    lines: list[str]
    buffer: str
    cursorVisible: bool
    modes: dict[str, bool | str]


class Event(TypedDict, total=False):
    data: str
    resize: list[int]


def command(*args: str) -> str:
    return subprocess.check_output(args, text=True, timeout=30).strip()


def screen(dev: str, workspace: str, events: list[Event]) -> Screen:
    response = subprocess.run(
        ["podman", "exec", "-i", dev, "node", f"{workspace}/container/tests/screen.mjs"],
        input=json.dumps(events), text=True, capture_output=True, check=True, timeout=15,
    )
    value: object = json.loads(response.stdout)

    if not isinstance(value, dict):
        raise ValueError("Malformed screen inspection response")

    fields = cast(dict[str, object], value)

    if not isinstance(fields.get("lines"), list):
        raise ValueError("Malformed screen inspection response")

    return cast(Screen, value)


def drain(master: int, events: list[Event], seconds: float) -> None:
    deadline = time.monotonic() + seconds

    while time.monotonic() < deadline:
        if select.select([master], [], [], min(0.1, max(0, deadline - time.monotonic())))[0]:
            try:
                data = os.read(master, 65536)
            except OSError:
                break

            if not data:
                break

            events.append({"data": base64.b64encode(data).decode("ascii")})


def visible(frame: Screen) -> bool:
    text = "\n".join(frame["lines"])

    return "honeyforge" in text and "q to quit" in text


def artifacts(container: str) -> None:
    process = subprocess.Popen(["podman", "export", container], stdout=subprocess.PIPE)
    assert process.stdout is not None
    names: set[str] = set()

    try:
        with tarfile.open(fileobj=process.stdout, mode="r|") as archive:
            for entry in archive:
                names.add(entry.name.removeprefix("./").rstrip("/"))
    finally:
        process.stdout.close()

        if process.poll() is None:
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)

    assert process.wait(timeout=30) == 0
    assert "app/dist/main.js" in names
    assert "app/node_modules/@opentui/core-linux-x64/libopentui.so" in names
    assert "usr/lib/node_modules_26/npm/LICENSE" in names
    assert "usr/lib/sysimage/rpm/rpmdb.sqlite" in names
    assert not any(name == "workspace" or name.startswith("workspace/") or name.startswith("opt/honeyforge-tools/") for name in names)

    for notice in ("LICENSE", "LICENSE-GHOSTTY", "LICENSE-FFMPEG", "FFMPEG-SOURCE.md", "LICENSE-WUFFS"):
        assert f"app/node_modules/@opentui/core-linux-x64/{notice}" in names, notice

    for source in ("opentui-0.8.3.tar.gz", "ffmpeg-9.0.2.tar.xz", "zlib-1.3.2.tar.gz"):
        assert f"app/licensing/sources/{source}" in names, source

    for excluded in ("src", "architecture", "tests", ".npm", ".git", "node_modules/typescript", "node_modules/typescript-language-server", "node_modules/eslint", "node_modules/pyright", "node_modules/@xterm"):
        assert not any(name == f"app/{excluded}" or name.startswith(f"app/{excluded}/") for name in names), excluded


def exercise(image: str, dev: str, workspace: str, exit_method: str) -> dict[str, object]:
    container = command("podman", "create", "-it", "--env", "TERM=xterm-256color", image)
    master, slave = pty.openpty()
    baseline = termios.tcgetattr(slave)
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
    events: list[Event] = []
    process: subprocess.Popen[bytes] | None = None

    try:
        artifacts(container)
        process = subprocess.Popen(
            ["podman", "start", "--attach", "--interactive", container],
            stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
        )
        deadline = time.monotonic() + 30

        while True:
            drain(master, events, 0.5)
            initial = screen(dev, workspace, events)

            if visible(initial):
                break

            assert process.poll() is None, initial
            assert time.monotonic() < deadline, initial

        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 16, 46, 0, 0))
        resize_start = len(events)
        events.append({"resize": [46, 16]})
        os.kill(process.pid, signal.SIGWINCH)
        drain(master, events, 2)
        resized = screen(dev, workspace, events)
        assert visible(resized), resized
        assert visible(screen(dev, workspace, events[resize_start:])), "No fresh repaint after resize"
        assert process.poll() is None
        dimensions = command("podman", "inspect", "--format", "{{.State.Running}}", container)
        assert dimensions == "true"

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
        assert command("podman", "inspect", "--format", "{{.State.ExitCode}}", container) == "0"
        final = screen(dev, workspace, events)
        assert final["buffer"] == "normal", final
        assert final["cursorVisible"], final
        assert final["modes"]["bracketedPasteMode"] is False, final
        assert final["modes"]["mouseTrackingMode"] == "none", final
        assert termios.tcgetattr(slave) == baseline, "Host PTY mode was not restored"

        return {"exit": exit_method, "container": container, "initial": initial, "resized": resized, "restored": final, "exitCode": 0, "hostPtyRestored": True}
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


def main() -> None:
    def interrupt(_signum: int, _frame: FrameType | None) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument("--dev-container", required=True)
    parser.add_argument("--workspace", required=True)
    args = parser.parse_args()
    image = cast(str, args.image)
    dev = cast(str, args.dev_container)
    workspace = cast(str, args.workspace)
    identity = command("podman", "image", "inspect", "--format", "{{.Id}}", image)
    results = [exercise(identity, dev, workspace, method) for method in ("q", "ctrl-c", "SIGINT", "SIGTERM")]
    output = Path("tests/output")
    output.mkdir(parents=True, exist_ok=True)
    (output / "runtime-terminal.json").write_text(json.dumps({"image": identity, "results": results}, indent=2) + "\n")
    print(f"Runtime native rendering, 80x24 → 46x16, q/Ctrl+C/SIGINT/SIGTERM, screen/mode restoration and artifact exclusions passed: {identity}")


if __name__ == "__main__":
    main()
