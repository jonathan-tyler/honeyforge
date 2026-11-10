"""Host-only OCI/PTY verification; application and screen parsing stay in containers."""

from __future__ import annotations

import argparse
import base64
import fcntl
import json
import os
from pathlib import Path
import pty
import re
import select
import signal
import struct
import subprocess
import sys
import tarfile
import termios
import time
from types import FrameType
from typing import TypedDict, cast


class Screen(TypedDict):
    lines: list[str]
    detailLines: list[str]
    rightCaps: list[int]
    buffer: str
    cursorVisible: bool
    unicodeVersion: str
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

    return "honeyforge" in text and "FAKE" in text and "q: quit" in text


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
    assert "app/src/components/attention-inbox/dist/infrastructure/fake-attention-inbox-source.js" in names
    assert "app/src/components/attention-inbox/dist/core/attention-inbox.js" in names
    assert "app/src/components/attention-inbox/package.json" in names
    assert "app/src/components/planning-overview/package.json" in names
    assert "app/src/components/planning-overview/dist/infrastructure/local-workflow-source.js" in names
    assert "app/node_modules/yaml/package.json" in names
    assert "app/node_modules/@opentui/core-linux-x64/libopentui.so" in names
    assert "usr/lib/node_modules_26/npm/LICENSE" in names
    assert "usr/lib/sysimage/rpm/rpmdb.sqlite" in names
    assert "usr/share/node-26/icudata/icudt78l.dat" in names
    assert "usr/share/licenses/nodejs26-full-i18n/LICENSE" in names
    assert not any(name == "workspace" or name.startswith("workspace/") or name.startswith("opt/honeyforge-tools/") for name in names)

    for notice in ("LICENSE", "LICENSE-GHOSTTY", "LICENSE-FFMPEG", "FFMPEG-SOURCE.md", "LICENSE-WUFFS"):
        assert f"app/node_modules/@opentui/core-linux-x64/{notice}" in names, notice

    for source in ("opentui-0.8.3.tar.gz", "ffmpeg-9.0.2.tar.xz", "zlib-1.3.2.tar.gz"):
        assert f"app/licensing/sources/{source}" in names, source

    for excluded in ("architecture", "tests", ".npm", ".git", "node_modules/typescript", "node_modules/typescript-language-server", "node_modules/eslint", "node_modules/pyright", "node_modules/@xterm"):
        assert not any(name == f"app/{excluded}" or name.startswith(f"app/{excluded}/") for name in names), excluded

    assert not any(name.startswith("app/src/") and not name.startswith("app/src/components/") for name in names if name != "app/src/components")
    assert not any(name.startswith("app/src/") and ("/tests/" in name or name.endswith((".tsbuildinfo", ".test.js", ".ts")) and not name.endswith(".d.ts")) for name in names)


def exercise(image: str, dev: str, workspace: str, exit_method: str, scenario: str) -> dict[str, object]:
    container = command("podman", "create", "-it", "--env", "TERM=xterm-256color", image, "--scenario", scenario)
    master, slave = pty.openpty()
    baseline = termios.tcgetattr(slave)
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 140, 0, 0))
    events: list[Event] = [{"resize": [140, 30]}]
    process: subprocess.Popen[bytes] | None = None
    frames: dict[str, Screen] = {}

    def capture(name: str, keys: bytes = b"") -> Screen:
        if keys:
            os.write(master, keys)

        drain(master, events, 0.35)
        frame = screen(dev, workspace, events)
        frames[name] = frame
        return frame

    def text(frame: Screen) -> str:
        return "\n".join(frame["lines"])

    def read_complete(name: str) -> str:
        frame = capture(f"{name}-start", b"\rg")
        read_lines: dict[int, str] = {}

        for page in range(100):
            position = re.search(r"details (\d+)-(\d+)/(\d+)", text(frame))
            assert position is not None, frame
            start, end, total = map(int, position.groups())

            for offset, line in enumerate(frame["detailLines"][3:-2][:end - start + 1]):
                read_lines[start + offset] = line

            if end == total:
                assert len(read_lines) == total, (len(read_lines), total)
                return "".join("".join(read_lines[index].split()) for index in range(1, total + 1))

            frame = capture(f"{name}-page-{page}", b"\x04")

        raise AssertionError("Details reading did not reach the end")

    try:
        if exit_method == "q":
            artifacts(container)

        assert command("podman", "inspect", "--format", "{{json .Mounts}}", container) == "[]"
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

        assert "reset on launch" in text(initial), initial

        if scenario == "empty":
            assert "0 items" in text(initial) and "Inbox empty" in text(initial), initial
            assert "No item selected" in text(capture("empty-details", b"\r"))
        else:
            assert "5 items" in text(initial) and "selected: question-1" in text(initial), initial
            assert len(initial["rightCaps"]) == 5 and len(set(initial["rightCaps"])) == 1, initial

            for glyph in ("?", "◇", "≡", "!", "·"):
                assert glyph in text(initial), (glyph, initial)

            selected = capture("selection-follows", b"j")
            assert "selected: approval-1" in text(selected) and "Item: approval-1" in text(selected), selected
            assert "Source: (not supplied)" in text(selected) and "Context (display only): (not supplied)" in text(selected), selected

            if scenario == "live":
                deadline = time.monotonic() + 10

                while True:
                    arrived = capture("arrival")

                    if "6 items" in text(arrived):
                        break

                    assert time.monotonic() < deadline, arrived

                assert "selected: approval-1" in text(arrived) and "Item: approval-1" in text(arrived), arrived
                assert "A new synthetic item arrived" in text(arrived), arrived
                assert len(arrived["rightCaps"]) == 6 and len(set(arrived["rightCaps"])) == 1, arrived

            if exit_method == "q":
                capture("first-item", b"g")
                complete = read_complete("wide-reading")
                assert "Longdescriptionsremainkeyboardreadable." * 12 + "DESCRIPTION-END" in complete
                assert "Source:syntheticpublisher/" + "longUnicodesource庭園/" * 8 + "SOURCE-END" in complete
                assert "/synthetic/opaque/" + "庭園-café-é/" * 40 + "CONTEXT-END" in complete
                capture("wide-back", b"\x1b")

        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 18, 64, 0, 0))
        resize_start = len(events)
        events.append({"resize": [64, 18]})
        os.kill(process.pid, signal.SIGWINCH)
        drain(master, events, 2)
        resized = screen(dev, workspace, events)
        assert visible(resized), resized
        assert visible(screen(dev, workspace, events[resize_start:])), "No fresh repaint after resize"
        assert process.poll() is None
        dimensions = command("podman", "inspect", "--format", "{{.State.Running}}", container)
        assert dimensions == "true"

        if exit_method == "q":
            assert "compact" in text(resized) and "Item: question-1" not in text(resized), resized
            assert len(resized["rightCaps"]) == 5 and len(set(resized["rightCaps"])) == 1, resized
            complete = read_complete("narrow-reading")
            assert "Groupidentity:orchard-east" in complete
            assert "Longdescriptionsremainkeyboardreadable." * 12 + "DESCRIPTION-END" in complete
            assert "Source:syntheticpublisher/" + "longUnicodesource庭園/" * 8 + "SOURCE-END" in complete
            assert "/synthetic/opaque/" + "庭園-café-é/" * 40 + "CONTEXT-END" in complete
            bottom = capture("narrow-bottom", b"G")
            assert "CONTEXT-END" in "".join(bottom["detailLines"]).replace(" ", ""), bottom
            top = capture("narrow-top", b"g")
            assert "Item: question-1" in text(top), top
            back = capture("narrow-back", b"\x1b")
            assert "List" in text(back) and "Item: question-1" not in text(back), back
            last = capture("last-item", b"G")
            assert "selected: notice-1" in text(last), last
            unicode = capture("unicode-details", b"\r")
            assert "庭園" in text(unicode) and "Café é" in text(unicode), unicode
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 140, 0, 0))
            events.append({"resize": [140, 30]})
            os.kill(process.pid, signal.SIGWINCH)
            restored_wide = capture("wide-again")
            assert "side by side" in text(restored_wide) and "selected: notice-1" in text(restored_wide), restored_wide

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

        return {"exit": exit_method, "scenario": scenario, "container": container, "initial": initial, "resized": resized, "frames": frames, "restored": final, "exitCode": 0, "hostPtyRestored": True}
    except BaseException:
        output = Path("tests/output")
        output.mkdir(parents=True, exist_ok=True)
        (output / "runtime-failure.json").write_text(json.dumps({"image": image, "scenario": scenario, "frames": frames, "events": events}, indent=2) + "\n")
        print(command("podman", "inspect", "--format", "{{json .State}}", container))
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


def main() -> None:
    # Imported checker modules must not create bytecode in the source checkout.
    sys.dont_write_bytecode = True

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
    results = [exercise(identity, dev, workspace, method, scenario) for method, scenario in (("q", "initial"), ("ctrl-c", "live"), ("SIGINT", "empty"), ("SIGTERM", "initial"))]
    from planning_runtime import exercise_planning

    planning = [exercise_planning(identity, dev, workspace, scenario, method) for scenario, method in (("initial", "q"), ("empty", "ctrl-c"), ("error", "SIGINT"), ("safe", "SIGTERM"))]
    output = Path("tests/output")
    output.mkdir(parents=True, exist_ok=True)
    (output / "runtime-terminal.json").write_text(json.dumps({"image": identity, "results": results, "planning": planning}, indent=2) + "\n")
    print(f"Runtime inbox initial/empty/live/reset, 140x30 → 64x18 → 140x30, Unicode cap alignment, complete keyboard reading, stable arrival selection, q/Ctrl+C/SIGINT/SIGTERM restoration and artifact exclusions passed: {identity}")
    print("Planning hierarchy/status, keyboard outline/full reading, Unicode/resize/stable scoped identity, empty/error/safe text, one read-only data mount and terminal/source restoration passed.")


if __name__ == "__main__":
    main()
