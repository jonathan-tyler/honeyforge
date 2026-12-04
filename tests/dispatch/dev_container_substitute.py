"""Executable CLI/engine substitute; models mounts but does not isolate the test task."""

import hashlib
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import cast

CONTAINER_CHECKOUT = "/workspaces/task"
CONTAINER_INSTRUCTIONS = "/run/dispatch/instructions"
CONTAINER_PACKET = "/run/dispatch/packet"
CONTAINER_HOME = "/run/dispatch/home"


@dataclass(frozen=True)
class DevContainerSubstitute:
    root: Path

    @classmethod
    def install(cls, root: Path, mode: str) -> "DevContainerSubstitute":
        root.mkdir()

        for executable in ("devcontainer", "podman"):
            launcher = root / executable
            launcher.write_bytes(f"#!{sys.executable}\n".encode() + Path(__file__).read_bytes())
            launcher.chmod(0o700)

        (root / "devcontainer.json").write_text('{"workspaceFolder":"/workspaces/task"}')
        (root / "fixture-mode").write_text(mode)
        (root / "fixture-task").write_text(str(Path(__file__).with_name("assignment_task.py")))

        return cls(root)

    @property
    def config(self) -> dict[str, object]:
        return {
            "execution_id": "test-podman",
            "cli": str(self.root / "devcontainer"),
            "podman": str(self.root / "podman"),
            "config": str(self.root / "devcontainer.json"),
            "command": ["/opt/task/develop"],
        }

    @property
    def state(self) -> dict[str, object]:
        return cast(dict[str, object], json.loads((self.root / "state.json").read_text()))

    def save(self, state: dict[str, object]) -> None:
        (self.root / "state.json").write_text(json.dumps(state))


def value(args: list[str], option: str) -> str:
    return args[args.index(option) + 1]


def cli(fixture: DevContainerSubstitute, args: list[str], mode: str) -> int:
    root = fixture.root
    checkout = Path(value(args, "--workspace-folder"))
    assert value(args, "--config") == str(root / "devcontainer.json")
    assert value(args, "--docker-path") == str(root / "podman")
    assert not {"HONEYFORGE_DISPATCH_CONFIG", "FORGEJO_TOKEN", "DOCKER_HOST"} & os.environ.keys()

    if args[0] == "up":
        labels = {
            key: contents
            for index, arg in enumerate(args)
            if arg == "--id-label"
            for key, contents in [args[index + 1].split("=", 1)]
        }

        assert labels.get("devcontainer.local_folder") == str(checkout)
        identity = hashlib.sha256(str(checkout).encode()).hexdigest()
        mount_plan = [
            (checkout, CONTAINER_CHECKOUT, False),
            (checkout.parent / "instructions", CONTAINER_INSTRUCTIONS, mode != "writable-input"),
            (checkout.parent / "packet", CONTAINER_PACKET, False),
            (checkout.parent / "home", CONTAINER_HOME, False),
        ]

        if mode == "extra-mount":
            mount_plan.append((root.parent / "private", "/unscoped", False))

        mounts = [
            {
                "source": str(source),
                "destination": destination,
                "type": "bind",
                "options": ["rbind", "rprivate", *(["ro"] if readonly else [])],
            }
            for source, destination, readonly in mount_plan
        ]

        oci = root / identity / "userdata" / "config.json"
        oci.parent.mkdir(parents=True)
        oci.write_text(
            json.dumps(
                {
                    "mounts": mounts,
                    "process": {"noNewPrivileges": True},
                    "linux": {
                        "namespaces": [{"type": t} for t in ("mount", "pid", "network", "ipc")]
                    },
                }
            )
        )
        fixture.save(
            {
                "Id": identity,
                "Config": {"Labels": labels},
                "State": {"Status": "running", "Running": True, "Pid": 101},
                "HostConfig": {"Privileged": False, "RestartPolicy": {"Name": "no"}},
                "OCIConfigPath": str(oci),
            }
        )

        print(
            json.dumps(
                {
                    "outcome": "error" if mode == "launch-failure" else "success",
                    "containerId": "e" * 64 if mode == "wrong-identity" else identity,
                    "remoteWorkspaceFolder": CONTAINER_CHECKOUT,
                }
            )
        )

        return 1 if mode == "launch-failure" else 0

    assert args[0] == "exec"
    assert fixture.state["Id"] == value(args, "--container-id")
    assert value(args, "--remote-env") == f"HOME={CONTAINER_HOME}"
    assert args[args.index("--") + 1 :] == [
        "/opt/task/develop",
        "--checkout",
        CONTAINER_CHECKOUT,
        "--instructions",
        CONTAINER_INSTRUCTIONS,
        "--packet",
        CONTAINER_PACKET,
    ]

    (root / "entered").touch()

    if mode == "entry-failure":
        (checkout.parent / "packet" / "report.md").write_text("not a task output")
        return 127

    return subprocess.run(
        [
            sys.executable,
            (root / "fixture-task").read_text(),
            "good",
            str(root.parent / "invocations.jsonl"),
            "--checkout",
            str(checkout),
            "--instructions",
            str(checkout.parent / "instructions"),
            "--packet",
            str(checkout.parent / "packet"),
        ],
        cwd=checkout,
        env={"PATH": "/usr/bin:/bin", "HOME": str(checkout.parent / "home")},
        check=False,
        timeout=10,
    ).returncode


def engine(fixture: DevContainerSubstitute, args: list[str], mode: str) -> int:
    assert args[0] == "--remote=false"
    command = args[1]

    if command == "info":
        print("false" if mode == "unavailable" else "true")
        return 0

    state = fixture.state
    identity = cast(str, state["Id"])

    if command == "ps":
        label = value(args, "--filter")
        filter_type, key, contents = label.split("=", 2)
        labels = cast(dict[str, dict[str, str]], state["Config"])["Labels"]

        assert filter_type == "label"

        if labels.get(key) == contents:
            print(identity)
    elif command == "container":
        assert args[2:] == ["inspect", identity]
        print(json.dumps([state]))
    else:
        assert command == "stop"
        assert args[-1] == identity
        (fixture.root / "stop-target").write_text(identity)

        if mode != "unconfirmed-stop":
            state["State"] = {"Status": "exited", "Running": False, "Pid": 0}
            fixture.save(state)

    return 0


def main() -> int:
    executable = Path(sys.argv[0])
    fixture = DevContainerSubstitute(executable.parent)
    mode = (fixture.root / "fixture-mode").read_text()

    if executable.name == "devcontainer":
        return cli(fixture, sys.argv[1:], mode)

    return engine(fixture, sys.argv[1:], mode)


if __name__ == "__main__":
    raise SystemExit(main())
