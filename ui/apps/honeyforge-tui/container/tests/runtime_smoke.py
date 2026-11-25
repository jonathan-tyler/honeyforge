"""Host-only OCI/PTY verification; application and screen parsing stay in containers."""

from __future__ import annotations

import argparse
import base64
import fcntl
import hashlib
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
    dimmedRows: list[int]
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
        ["podman", "exec", "-i", dev, "node", f"{workspace}/apps/honeyforge-tui/container/tests/screen.mjs"],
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
    sources = cast(list[dict[str, str]], json.loads(Path("../licensing/sources.json").read_text()))
    expected = {f"app/licensing/sources/{source['name']}": source["sha256"] for source in sources}
    additions = cast(dict[str, object], json.loads(Path("../licensing/runtime-additions.json").read_text()))
    runtime_files = cast(list[dict[str, str]], additions["files"])

    expected.update({entry["path"].lstrip("/"): entry["sha256"] for entry in runtime_files})
    hashes: dict[str, str] = {}

    try:
        with tarfile.open(fileobj=process.stdout, mode="r|") as archive:
            for entry in archive:
                name = entry.name.removeprefix("./").rstrip("/")
                names.add(name)

                if name in expected:
                    content = archive.extractfile(entry)
                    assert content is not None, name
                    digest = hashlib.sha256()

                    while chunk := content.read(1024 * 1024):
                        digest.update(chunk)

                    hashes[name] = digest.hexdigest()
    finally:
        process.stdout.close()

        if process.poll() is None:
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)

    assert process.wait(timeout=30) == 0
    assert "app/apps/honeyforge-tui/dist/main.js" in names
    assert "app/components/attention-inbox/dist/infrastructure/fake-attention-inbox-source.js" in names
    assert "app/components/attention-inbox/dist/core/attention-inbox-component-application.js" in names
    assert "app/components/attention-inbox/package.json" in names
    assert "app/components/planning-overview/package.json" in names
    assert "app/node_modules/@opentui/core-linux-x64/libopentui.so" in names
    assert "usr/lib/node_modules_26/npm/LICENSE" in names
    assert "usr/lib/sysimage/rpm/rpmdb.sqlite" in names
    assert "usr/share/node-26/icudata/icudt78l.dat" in names
    assert "usr/share/licenses/nodejs26-full-i18n/LICENSE" in names
    assert not any(name == "workspace" or name.startswith("workspace/") or name.startswith("opt/honeyforge-tools/") for name in names)

    for notice in ("LICENSE", "LICENSE-GHOSTTY", "LICENSE-FFMPEG", "FFMPEG-SOURCE.md", "LICENSE-ZLIB", "LICENSE-LCMS2", "LICENSE-LIBWEBP", "PATENTS-LIBWEBP", "AUTHORS-LIBWEBP", "LICENSE-STB", "LICENSE-WUFFS"):
        assert f"app/node_modules/@opentui/core-linux-x64/{notice}" in names, notice

    assert hashes == expected, (hashes, expected)

    for notice in ("LICENSE.md", "THIRD_PARTY_NOTICES.md", "licensing/relinking.md", "licensing/yoga-LICENSE", "licensing/base-runtime.json", "licensing/runtime-additions.json"):
        assert f"app/{notice}" in names, notice

    for suffix in (".wasm", ".scm"):
        assert any(name.startswith("app/node_modules/@opentui/core/assets/") and name.endswith(suffix) for name in names), suffix

    for excluded in ("architecture", "tests", ".npm", ".git", "node_modules/typescript", "node_modules/typescript-language-server", "node_modules/eslint", "node_modules/pyright", "node_modules/@xterm"):
        assert not any(name == f"app/{excluded}" or name.startswith(f"app/{excluded}/") for name in names), excluded

    for name in names:
        parts = Path(name).parts
        assert not any(part in {".git", "tests", "__tests__", "testing"} for part in parts), name
        assert not name.startswith("app/node_modules/@opentui/core/testing."), name
        assert not (name.startswith("app/") and re.search(r"(?:^|[.-])test[.-]", parts[-1])), name
        assert not any(parts[index - 1] == "node_modules" and part in {"typescript", "typescript-language-server", "eslint", "pyright", "@xterm"} for index, part in enumerate(parts) if index > 0), name
        assert not name.endswith((".tsbuildinfo", ".test.js")), name
        assert not (name.startswith(("app/apps/", "app/components/")) and ("src" in parts or name.endswith(".ts") and not name.endswith(".d.ts"))), name
        assert not (parts[-1] in {"git", "tsc", "tsserver", "typescript-language-server"} and any(part in {"bin", ".bin", "sbin"} for part in parts)), name
        assert "workflow" not in name.lower(), name

    output = Path("tests/output")
    output.mkdir(parents=True, exist_ok=True)
    (output / "runtime-artifact.json").write_text(json.dumps({"container": container, "entries": sorted(names), "verifiedHashes": hashes}, indent=2) + "\n")


def exercise(image: str, dev: str, workspace: str, exit_method: str, scenario: str | None) -> dict[str, object]:
    args = ["--scenario", scenario] if scenario is not None else []
    container = command("podman", "create", "-it", "--env", "TERM=xterm-256color", image, *args)
    print(f"Owned disposable runtime container: {container}", flush=True)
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

    def markers(frame: Screen) -> list[str]:
        return re.findall(r"^[> ] ❬ (\[[us][-A]\])", text(frame), re.MULTILINE)

    def importance_order(frame: Screen, expected: list[str]) -> None:
        rows = re.findall(r"^[> ] ❬ \[[us][-A]\] (.*?) ❭", text(frame), re.MULTILINE)

        assert len(rows) == len(expected), frame

        for row, prefix in zip(rows, expected, strict=True):
            assert row.startswith(prefix), (prefix, row, frame)

        assert len(set(frame["rightCaps"])) == 1, frame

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
        if exit_method == "q" and scenario is None:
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
        assert "shown" in text(initial), initial

        if scenario == "empty":
            assert "0 items" in text(initial) and "Inbox empty" in text(initial), initial
            assert "No item selected" in text(capture("empty-details", b"\r"))
            empty_filtered = capture("empty-filter-and-actions", b"123xfj\x1b")

            assert "0 items" in text(empty_filtered) and "Inbox empty" in text(empty_filtered), empty_filtered
        elif scenario == "importance":
            assert "7 items" in text(initial) and "selected: review-2" in text(initial), initial
            assert "1:high 2:medium 3:low" in text(initial), initial
            importance_order(initial, [
                "[medium] Design studio ≡ Compare", "[medium] Orchard ? Which",
                "[medium] Orchard ◇ Approve", "[medium] 庭園 · Equal",
                "[medium] Design studio ≡ Review", "[medium] Design studio ! Read",
                "[medium] 庭園 · Café",
            ])

            low = capture("importance-wide-low-unvisited", b"3")

            assert "selected: review-2" in text(low) and "Item: review-2" in text(low), low
            assert "Group importance: low" in text(low) and "Seen: no | Actioned: no" in text(low), low
            importance_order(low, [
                "[medium] Orchard ? Which", "[medium] Orchard ◇ Approve",
                "[medium] 庭園 · Equal", "[medium] 庭園 · Café",
                "[low] Design studio ≡ Compare", "[low] Design studio ≡ Review",
                "[low] Design studio ! Read",
            ])

            deadline = time.monotonic() + 20

            while True:
                arrived = capture("importance-late-low-group")

                if "8 items" in text(arrived):
                    break

                assert time.monotonic() < deadline, arrived

            assert "selected: review-2" in text(arrived) and "Item: review-2" in text(arrived), arrived
            assert markers(arrived) == ["[u-]"] * 8, arrived
            importance_order(arrived, [
                "[medium] Orchard ? Which", "[medium] Orchard ◇ Approve",
                "[medium] 庭園 · Equal", "[medium] 庭園 · Café",
                "[low] Design studio · A new", "[low] Design studio ≡ Compare",
                "[low] Design studio ≡ Review", "[low] Design studio ! Read",
            ])

            high = capture("importance-wide-high", b"1")

            importance_order(high, [
                "[high] Design studio · A new", "[high] Design studio ≡ Compare",
                "[high] Design studio ≡ Review", "[high] Design studio ! Read",
                "[medium] Orchard ? Which", "[medium] Orchard ◇ Approve",
                "[medium] 庭園 · Equal", "[medium] 庭園 · Café",
            ])
            assert "selected: review-2" in text(high) and "Item: review-2" in text(high), high
            assert markers(high) == ["[u-]"] * 8, high
            medium = capture("importance-wide-medium", b"2")

            importance_order(medium, [
                "[medium] Design studio · A new", "[medium] Design studio ≡ Compare",
                "[medium] Orchard ? Which", "[medium] Orchard ◇ Approve",
                "[medium] 庭園 · Equal", "[medium] Design studio ≡ Review",
                "[medium] Design studio ! Read", "[medium] 庭園 · Café",
            ])
            assert "selected: review-2" in text(medium) and "Item: review-2" in text(medium), medium
            assert markers(medium) == ["[u-]"] * 8, medium
            tiers = capture("importance-wide-three-tiers", b"1G3")

            importance_order(tiers, [
                "[high] Design studio · A new", "[high] Design studio ≡ Compare",
                "[high] Design studio ≡ Review", "[high] Design studio ! Read",
                "[medium] Orchard ? Which", "[medium] Orchard ◇ Approve",
                "[low] 庭園 · Equal", "[low] 庭園 · Café",
            ])
            assert "selected: notice-1" in text(tiers) and "Item: notice-1" in text(tiers), tiers
            assert markers(tiers) == ["[u-]"] * 7 + ["[s-]"], tiers
        else:
            assert "5 items" in text(initial) and "selected: question-1" in text(initial), initial
            assert len(initial["rightCaps"]) == 5 and len(set(initial["rightCaps"])) == 1, initial
            assert markers(initial) == ["[u-]"] * 5, initial
            assert text(initial).count("[medium]") == 5, initial
            assert "Group importance: medium" in text(initial), initial
            assert "x: actioned" in text(initial) and "f: hide/show" in text(initial), initial

            if exit_method == "q":
                actioned = capture("wide-actioned-unseen", b"x")

                assert markers(actioned) == ["[uA]"] + ["[u-]"] * 4, actioned
                assert actioned["dimmedRows"] == [3], actioned
                assert "Seen: no | Actioned: yes" in text(actioned), actioned
                reversed_action = capture("wide-actioned-reversed", b"x")

                assert markers(reversed_action) == ["[u-]"] * 5, reversed_action
                assert reversed_action["dimmedRows"] == [], reversed_action
                capture("wide-actioned-again", b"x")

                hidden = capture("wide-selected-hidden", b"f")

                assert "4 items" in text(hidden) and "selected: approval-1" in text(hidden), hidden
                assert markers(hidden) == ["[u-]"] * 4, hidden
                restored = capture("wide-restored-not-visited", b"f")

                assert "selected: approval-1" in text(restored), restored
                assert markers(restored) == ["[uA]"] + ["[u-]"] * 4, restored
                visited = capture("wide-deliberate-visit", b"k")

                assert markers(visited) == ["[sA]"] + ["[u-]"] * 4, visited
                capture("wide-return-to-unactioned", b"x")

            for glyph in ("?", "◇", "≡", "!", "·"):
                assert glyph in text(initial), (glyph, initial)

            selected = capture("selection-follows", b"j")
            assert "selected: approval-1" in text(selected) and "Item: approval-1" in text(selected), selected
            assert "Source: (not supplied)" in text(selected) and "Context (display only): (not supplied)" in text(selected), selected
            assert markers(selected)[1] == "[s-]", selected
            assert markers(selected)[2:] == ["[u-]"] * 3, selected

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
                assert markers(arrived) == ["[u-]", "[s-]"] + ["[u-]"] * 4, arrived
                survivor = capture("arrival-filter-surviving-selection", b"xf")

                assert "selected: question-1" in text(survivor), survivor
                assert markers(survivor) == ["[u-]"] * 5, survivor
                shown = capture("arrival-restored-markers", b"f")

                assert "selected: question-1" in text(shown), shown
                assert markers(shown) == ["[u-]", "[sA]"] + ["[u-]"] * 4, shown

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

        if scenario == "importance":
            assert "selected: notice-1" in text(resized) and "compact" in text(resized), resized
            narrow = capture("importance-narrow-details", b"\r1")

            assert "Item: notice-1" in text(narrow) and "Group importance: high" in text(narrow), narrow
            assert "Café é" in text(narrow), narrow
            hidden = capture("importance-narrow-hidden-replacement", b"3xf")

            assert "selected: arrival-2" in text(hidden) and "Item: arrival-2" in text(hidden), hidden
            assert "Group importance: high" in text(hidden) and "Seen: no | Actioned: no" in text(hidden), hidden
            retained = capture("importance-narrow-hidden-reorder", b"3f\x1b")

            assert "selected: arrival-2" in text(retained), retained
            importance_order(retained, [
                "[medium] Orchard ? Which", "[medium] Orchard ◇ Approve",
                "[low] Design studio · A new", "[low] Design studio ≡ Compare",
                "[low] 庭園 · Equal", "[low] Design studio ≡ Review",
                "[low] Design studio ! Read", "[low] 庭園 · Café",
            ])
            assert markers(retained) == ["[u-]"] * 7 + ["[sA]"], retained
            capture("importance-narrow-medium-retained", b"2f")

            all_hidden = capture("importance-all-hidden-safe-keys", b"xxxxxxx123\r")

            assert "0 items" in text(all_hidden) and "No item selected" in text(all_hidden), all_hidden
            capture("importance-all-hidden-back", b"\x1b")

            restored = capture("importance-filter-restored", b"f")

            importance_order(restored, [
                "[medium] Design studio · A new", "[medium] Design studio ≡ Compare",
                "[medium] Orchard ? Which", "[medium] Orchard ◇ Approve",
                "[medium] Design studio ≡ Review", "[medium] Design studio ! Read",
                "[low] 庭園 · Equal", "[low] 庭園 · Café",
            ])
            assert markers(restored) == ["[uA]"] * 7 + ["[sA]"], restored
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 140, 0, 0))
            events.append({"resize": [140, 30]})
            os.kill(process.pid, signal.SIGWINCH)
            wide = capture("importance-wide-retained-after-resize")

            assert "selected: arrival-2" in text(wide) and "Item: arrival-2" in text(wide), wide
            assert "Group importance: medium" in text(wide) and "Seen: no | Actioned: yes" in text(wide), wide
            assert markers(wide) == ["[uA]"] * 7 + ["[sA]"], wide
        elif exit_method == "q":
            assert "compact" in text(resized) and "Item: question-1" not in text(resized), resized
            assert len(resized["rightCaps"]) == 5 and len(set(resized["rightCaps"])) == 1, resized
            assert markers(resized) == ["[s-]", "[s-]"] + ["[u-]"] * 3, resized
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
            narrow_actioned = capture("narrow-actioned-details", b"x")

            assert "Seen: yes | Actioned: yes" in text(narrow_actioned), narrow_actioned
            narrow_reversed = capture("narrow-actioned-reversed", b"x")

            assert "Seen: yes | Actioned: no" in text(narrow_reversed), narrow_reversed
            capture("narrow-list", b"\x1b")

            survivor = capture("narrow-surviving-selection", b"gxfj")

            assert "selected: review-1" in text(survivor), survivor
            restored = capture("narrow-show-surviving-selection", b"f")

            assert "selected: review-1" in text(restored), restored
            assert markers(restored) == ["[sA]", "[s-]", "[s-]", "[u-]", "[s-]"], restored
            capture("narrow-hide-again", b"f")

            # Marking while hidden replaces selection automatically, without a visit.
            all_hidden = capture("narrow-all-hidden", b"xxxx")

            assert "0 items" in text(all_hidden) and "selected: none" in text(all_hidden), all_hidden
            assert "All hidden; f shows actioned." in text(all_hidden), all_hidden
            assert markers(all_hidden) == [], all_hidden
            empty_details = capture("narrow-all-hidden-details", b"\rjx")

            assert "No item selected" in text(empty_details), empty_details
            capture("narrow-empty-back", b"\x1b")

            all_restored = capture("narrow-all-restored-unvisited", b"f")

            assert "5 items" in text(all_restored) and "selected: question-1" in text(all_restored), all_restored
            assert markers(all_restored) == ["[sA]", "[sA]", "[sA]", "[uA]", "[sA]"], all_restored
            assert all_restored["dimmedRows"] == [3, 4, 5, 6, 7], all_restored
            capture("narrow-back-to-unicode", b"G\r")
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 140, 0, 0))
            events.append({"resize": [140, 30]})
            os.kill(process.pid, signal.SIGWINCH)
            restored_wide = capture("wide-again")
            assert "side by side" in text(restored_wide) and "selected: notice-1" in text(restored_wide), restored_wide
            assert markers(restored_wide) == ["[sA]", "[sA]", "[sA]", "[uA]", "[sA]"], restored_wide
            capture("wide-list", b"\x1b")

            wide_hidden = capture("wide-all-hidden", b"f")

            assert "0 items" in text(wide_hidden) and "All hidden; f shows actioned." in text(wide_hidden), wide_hidden
            assert "No item selected" in text(wide_hidden), wide_hidden
            wide_shown = capture("wide-all-restored", b"f")

            assert markers(wide_shown) == ["[sA]", "[sA]", "[sA]", "[uA]", "[sA]"], wide_shown

        if exit_method == "q":
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 6, 23, 0, 0))
            events.append({"resize": [23, 6]})
            os.kill(process.pid, signal.SIGWINCH)
            tiny = capture("tiny-enlarge-message")

            assert "Enlarge terminal" in text(tiny), tiny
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
    planning: list[dict[str, object]] = []

    for arguments in (["--view", "planning"], ["--planning-source", "/unavailable-source"], ["--view", "planning", "--planning-source", "/unavailable-source"]):
        container = command("podman", "create", identity, *arguments)
        print(f"Owned disposable planning-rejection container: {container}", flush=True)

        try:
            assert command("podman", "inspect", "--format", "{{json .Mounts}}", container) == "[]"
            rejection = subprocess.run(["podman", "start", "--attach", container], capture_output=True, text=True, timeout=30)
            diagnostic = rejection.stdout + rejection.stderr

            assert rejection.returncode != 0, diagnostic
            assert "Built-in planning is unavailable; no planning source is read" in diagnostic, diagnostic
            assert "ENOENT" not in diagnostic and "\x1b[" not in diagnostic and "FAKE /" not in diagnostic, diagnostic
            planning.append({"container": container, "arguments": arguments, "exit": rejection.returncode, "diagnostic": diagnostic})
        finally:
            command("podman", "rm", "--force", container)

    results = [exercise(identity, dev, workspace, method, scenario) for method, scenario in (("q", None), ("q", "initial"), ("q", "importance"), ("ctrl-c", "live"), ("SIGINT", "empty"), ("SIGTERM", "initial"))]
    output = Path("tests/output")
    output.mkdir(parents=True, exist_ok=True)
    (output / "runtime-terminal.json").write_text(json.dumps({"image": identity, "planningRejection": planning, "results": results}, indent=2) + "\n")
    print(f"Runtime inbox deliberate seen/actioned reversal/filter/selected/all-hidden/reset, 140x30 → 64x18 → 140x30, Unicode cap alignment, complete keyboard reading, stable arrival selection, q/Ctrl+C/SIGINT/SIGTERM restoration and artifact exclusions passed: {identity}")
    print("Group importance keyboard high/medium/low, tier/receipt/identity order, existing/late group scope, automatic-move markers, selected details, filtering, both layouts/resize, and fresh medium reset passed.")


if __name__ == "__main__":
    main()
