#!/usr/bin/env python3
"""Model the Podman command boundary without running an engine or workload."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import cast

OWNER = "io.honeyforge.agentgateway.proof"
ROLE = "com.docker.compose.service"
CONTAINERS = {
    "gateway": "1" * 64,
    "mcp-upstream": "2" * 64,
    "model-upstream": "3" * 64,
    "excluded-upstream": "4" * 64,
    "probe": "5" * 64,
}
ROLES_BY_ID = {container_id: role for role, container_id in CONTAINERS.items()}
NETWORKS = {"routes": "a" * 64, "excluded": "b" * 64}
PIDS = {container_id: index for index, container_id in enumerate(CONTAINERS.values(), 100)}


def oci_file(state: Path, container_id: str) -> Path:
    return state / container_id / "storage" / container_id / "userdata" / "config.json"


def initialized_bindings(
    state: Path, project: str, service: str, container_id: str, fault: str
) -> dict[str, object]:
    oci = oci_file(state, container_id)
    run_dir = state / container_id / "run" / container_id / "userdata"
    source_file = {
        "gateway": "config.yaml",
        "probe": "probe.py",
    }.get(service, "standin.py")
    source = str(Path.cwd() / source_file)
    destination = f"/fixture/{source_file}"
    network_names = {
        "gateway": ("routes",),
        "mcp-upstream": ("routes",),
        "model-upstream": ("routes",),
        "excluded-upstream": ("excluded",),
        "probe": ("routes", "excluded"),
    }[service]

    netns = f"/run/user/1000/netns/ns-{service}"
    attachments = {
        f"{project}_{name}": {"NetworkID": NETWORKS[name], "IPAddress": "10.89.0.2"}
        for name in network_names
    }
    hosts = str(run_dir / "hosts")
    hostname = str(run_dir / "hostname")
    resolv_conf = str(run_dir / "resolv.conf")
    mounts: list[dict[str, str | list[str]]] = [
        {"source": source, "destination": destination, "type": "bind", "options": ["ro"]},
        {"source": "proc", "destination": "/proc", "type": "proc", "options": []},
        {"source": hosts, "destination": "/etc/hosts", "type": "bind", "options": ["ro"]},
        {"source": hostname, "destination": "/etc/hostname", "type": "bind", "options": ["ro"]},
        {
            "source": resolv_conf,
            "destination": "/etc/resolv.conf",
            "type": "bind",
            "options": ["ro"],
        },
        {
            "source": str(oci.parent / "shm"),
            "destination": "/dev/shm",
            "type": "bind",
            "options": ["ro"],
        },
        {
            "source": str(run_dir / ".containerenv"),
            "destination": "/run/.containerenv",
            "type": "bind",
            "options": ["ro"],
        },
        {
            "source": str(oci.parent / "passwd"),
            "destination": "/etc/passwd",
            "type": "bind",
            "options": ["bind", "rprivate", "ro", "nosuid", "noexec", "nodev"],
        },
    ]

    if fault == "extra-mount":
        mounts.append(
            {
                "source": "/unapproved",
                "destination": "/other",
                "type": "bind",
                "options": ["ro"],
            }
        )
    elif fault == "writable-mount":
        mounts[0]["options"] = ["rw"]
    elif fault == "missing-mount":
        mounts.pop(0)
    elif fault == "wrong-network-id":
        attachments[f"{project}_{network_names[0]}"]["NetworkID"] = "f" * 64
    elif fault == "missing-network":
        attachments.clear()
    elif fault == "extra-network":
        attachments["podman"] = {"NetworkID": "e" * 64, "IPAddress": "10.88.0.2"}
    elif fault == "no-endpoint":
        attachments[f"{project}_{network_names[0]}"]["IPAddress"] = ""
    elif fault == "projected-networks":
        for attachment in attachments.values():
            attachment["IPAddress"] = ""

        netns = ""

    spec: dict[str, object] = {
        "root": {"readonly": True},
        "linux": {
            "namespaces": [{"type": "network", "path": f"/run/user/1000/netns/ns-{service}"}]
        },
        "mounts": mounts,
    }

    if fault == "oci-hook":
        spec["hooks"] = {"prestart": [{"path": "/unapproved-hook"}]}
    elif fault == "spec-changed-since-init":
        spec["annotations"] = {"example.fixture-state": "changed"}

    if fault == "absent-oci-file":
        oci.unlink(missing_ok=True)
    else:
        oci.write_text(json.dumps(spec))

    return {
        "Id": "f" * 64 if fault == "wrong-id" else container_id,
        "OCIConfigPath": "" if fault == "missing-oci" else str(oci),
        "StaticDir": str(oci.parent),
        "HostsPath": hosts,
        "HostnamePath": hostname,
        "ResolvConfPath": resolv_conf,
        "State": {
            "Status": "created" if fault == "lost-initialization" else "initialized",
            "Running": False,
            "Pid": 0 if fault == "missing-pid" else PIDS[container_id],
        },
        "Mounts": [{"Type": "bind", "Source": source, "Destination": destination, "RW": False}],
        "NetworkSettings": {"SandboxKey": netns, "Networks": attachments},
    }


def read_labels(file: Path) -> dict[str, str]:
    # Only this model and the fixture's seeded resources write these label objects.
    return cast("dict[str, str]", json.loads(file.read_text()))


def matches_label(labels: dict[str, str], expression: str) -> bool:
    key, equals, value = expression.partition("=")

    return labels.get(key) == value if equals else key in labels


def listed_ids(args: list[str], label_files: dict[str, Path], *, unscoped: bool) -> list[str]:
    filters = [
        args[index + 1] if arg in {"--filter", "-f"} else arg.removeprefix("--filter=")
        for index, arg in enumerate(args)
        if arg in {"--filter", "-f"} or arg.startswith("--filter=")
    ]

    assert all(expr.startswith("label=") for expr in filters), filters
    expressions = [expr.removeprefix("label=") for expr in filters]

    return [
        resource_id
        for resource_id, file in sorted(label_files.items())
        if unscoped or all(matches_label(read_labels(file), expr) for expr in expressions)
    ]


def model_network(
    args: list[str],
    state: Path,
    project: str,
    network_names: dict[str, str],
    fault: str,
    *,
    unscoped: bool,
) -> int:
    action = args[0]

    if action == "create":
        assert "--internal" in args and f"{OWNER}={project}" in args
        _ = (state / network_names[args[-1]]).write_text(json.dumps({OWNER: project}))

    if action == "ls":
        label_files = {
            item.name: item for item in state.iterdir() if len(item.name) == 64 and item.is_file()
        }

        print("\n".join(listed_ids(args, label_files, unscoped=unscoped)))

    if action == "inspect":
        print(
            json.dumps(
                [
                    {
                        "id": network_id,
                        "name": name,
                        "internal": fault != "nonprivate" or not name.endswith("_routes"),
                        "driver": "bridge",
                        "labels": read_labels(state / network_id),
                    }
                    for name, network_id in network_names.items()
                    if network_id in args[1:] and (state / network_id).exists()
                ]
            )
        )

    if action == "rm":
        (state / args[-1]).unlink()

    assert action in {"create", "ls", "inspect", "rm"}, args

    return 0


def model_crun(state: Path, args: list[str], fault: str) -> int:
    action, *options, container_id = args
    assert container_id in PIDS

    with (state / "oci-calls.jsonl").open("a") as log:
        _ = log.write(json.dumps([action, container_id]) + "\n")

    match action:
        case "create":
            bundle = oci_file(state, container_id).parent
            assert options == ["--bundle", str(bundle), "--pid-file", str(bundle / "pidfile")]
            assert oci_file(state, container_id).is_file()
        case "state":
            assert not options
            bundle = state if fault == "late-bundle" else oci_file(state, container_id).parent

            print(
                json.dumps(
                    {
                        "id": "f" * 64 if fault == "late-id" else container_id,
                        "status": "stopped" if fault == "late-state" else "created",
                        "pid": PIDS[container_id] + int(fault == "late-pid"),
                        "bundle": str(bundle),
                    }
                )
            )
        case "start":
            assert not options
            (state / container_id / "started").touch()
        case _:
            raise AssertionError(f"Unexpected runtime call: {args}")

    return 0


def call_checked_runtime(runtime: str, action: str, container_id: str) -> int:
    assert private_policy_path(runtime).is_file()
    options: list[str] = []

    if action == "create":
        bundle = oci_file(Path(os.environ["MODEL_DIR"]), container_id).parent
        options = ["--bundle", str(bundle), "--pid-file", str(bundle / "pidfile")]

    # Model a global runtime option for both the original command and its state read.
    return subprocess.run(
        [runtime, "--root", "/modeled/oci/state", action, *options, container_id], check=False
    ).returncode


def private_policy_path(value: str) -> Path:
    target = Path(value)
    parent = Path(os.environ["TMPDIR"]).resolve()

    assert target != parent and target.resolve().is_relative_to(parent), value

    return target


def main() -> int:
    raw_args = sys.argv[1:]
    state = Path(os.environ["MODEL_DIR"])
    fault_service, _, fault = os.environ["MODEL_FAULT"].partition(":")

    if Path(sys.argv[0]).name == "readelf":
        assert raw_args == ["-n", str(state / "bin/podman")]
        checked_build = "e3060dad124cb92ec142eb56cd7e7a92a4823b0f"
        build = {"build": "unchecked", "build-prefix": checked_build + "0"}.get(
            fault_service, checked_build
        )

        print(f"Build ID: {build}")
        return 0

    if Path(sys.argv[0]).name == "crun":
        assert raw_args[:2] == ["--root", "/modeled/oci/state"]
        issue = fault if CONTAINERS.get(fault_service) == raw_args[-1] else ""

        return model_crun(state, raw_args[2:], issue)

    global_args = {"--remote=false", "--default-mounts-file=/dev/null", ""}
    policy_args = ("--hooks-dir=", "--cdi-spec-dir=", "--runtime=")
    args = [arg for arg in raw_args if arg not in global_args and not arg.startswith(policy_args)]
    runtime = next(
        (arg.removeprefix("--runtime=") for arg in raw_args if arg.startswith("--runtime=")), ""
    )
    project = os.environ["AGENTGATEWAY_FIXTURE_PROJECT"]
    names = {f"{project}_{role}_1": container_id for role, container_id in CONTAINERS.items()}
    network_names = {f"{project}_{role}": network_id for role, network_id in NETWORKS.items()}
    probe_readback = state / "probe-readback"
    # Negative controls leave preflight and both before-start inventory checks intact.
    cleanup_fault = fault if fault_service == "cleanup" and probe_readback.exists() else ""

    with (state / "calls.jsonl").open("a") as log:
        _ = log.write(json.dumps(raw_args) + "\n")

    match args:
        case ["--version"]:
            print("podman version 5.8.8" if fault_service == "engine" else "podman version 5.8.9")
        case ["ps", *_] if "json" in args:
            print("[]")
        case ["ps", *_]:
            label_files = {file.parent.name: file for file in state.glob("*/labels.json")}

            print("\n".join(listed_ids(args, label_files, unscoped=cleanup_fault == "container")))
        case ["network", *network_args]:
            issue = fault if fault_service == "network" else ""
            changed_network = state / CONTAINERS.get(fault_service, "-") / "nonprivate"

            if changed_network.exists():
                issue = "nonprivate"

            if network_args[0] == "exists":
                target = network_args[-1]
                return int(not (state / network_names.get(target, target)).exists())

            return model_network(
                network_args,
                state,
                project,
                network_names,
                issue,
                unscoped=cleanup_fault == "network",
            )
        case ["container", "exists", target]:
            return int(not (state / names.get(target, target)).exists())
        case ["create", *_]:
            name = next(arg.removeprefix("--name=") for arg in args if arg.startswith("--name="))
            assert f"{OWNER}={project}" in args

            container = state / names[name]

            container.mkdir()
            _ = (container / "labels.json").write_text(json.dumps({OWNER: project}))
            _ = (container / "runtime").write_text(runtime)
        case [
            "container",
            "inspect",
            "--format",
            "{{.Id}} {{.State.Status}} {{.State.ExitCode}}",
            container_id,
        ]:
            assert container_id == CONTAINERS["probe"]
            assert (state / container_id / "started").exists()
            terminal = {
                "unfinished": "running 0",
                "stopped": "stopped 0",
                "reported-nonzero": "exited 23",
            }.get(fault, "exited 0")
            reported_id = "f" * 64 if fault == "wrong-terminal-id" else container_id

            if fault_service == "cleanup":
                probe_readback.touch()

            print(reported_id, terminal)
        case ["container", "init", container_id]:
            assert (state / container_id).is_dir()
            assert (state / container_id / "runtime").read_text() == runtime
            service = ROLES_BY_ID[container_id]
            issue = fault if fault_service == service else ""

            if issue == "bypass-init":
                return 0

            # Podman writes the bundle before conmon calls the OCI runtime.
            oci_file(state, container_id).parent.mkdir(parents=True)
            init_issue = "" if issue in {"absent-oci-file", "spec-changed-since-init"} else issue
            _ = initialized_bindings(state, project, service, container_id, init_issue)
            exit_code = call_checked_runtime(runtime, "create", container_id)

            if exit_code != 0:
                return exit_code

            print(container_id)
        case ["container", "inspect", subject]:
            container_id = names.get(subject, subject)
            assert (state / container_id).is_dir()
            service = ROLES_BY_ID[container_id]
            issue = fault if fault_service == service else ""
            inspected: dict[str, object] = {
                "Id": container_id,
                "Name": f"{project}_{service}_1",
                "State": {"Status": "created", "Running": False},
                "Pod": "",
                "Dependencies": ["f" * 64] if issue == "dependency" else [],
                "HostConfig": {"PortBindings": {}},
                "OCIRuntime": (state / container_id / "runtime").read_text(),
                "Config": {
                    "Labels": {**read_labels(state / container_id / "labels.json"), ROLE: service}
                },
            }

            if subject == container_id:
                assert oci_file(state, container_id).parent.is_dir()
                inspected.update(initialized_bindings(state, project, service, container_id, issue))

                if issue == "wrong-runtime":
                    inspected["OCIRuntime"] = "crun"
                elif issue in {"tainted-hooks", "tainted-cdi"}:
                    prefix = "--hooks-dir=" if issue == "tainted-hooks" else "--cdi-spec-dir="
                    policy_dir = next(
                        arg.removeprefix(prefix) for arg in raw_args if arg.startswith(prefix)
                    )

                    (private_policy_path(policy_dir) / ".foreign.json").touch()
                elif issue == "nonprivate-after-init":
                    (state / container_id / "nonprivate").touch()

            print(json.dumps([inspected]))
        case ["start", *subjects]:
            for key in subjects:
                if key == "--attach":
                    continue

                assert oci_file(state, key).is_file()
                assert (state / key / "runtime").read_text() == runtime

                if key == CONTAINERS.get(fault_service):
                    if fault == "bypass-start":
                        continue

                    if fault == "late-reinit":
                        return call_checked_runtime(runtime, "create", key)

                    if fault == "late-spec":
                        _ = initialized_bindings(state, project, fault_service, key, "extra-mount")

                exit_code = call_checked_runtime(runtime, "start", key)

                if exit_code != 0:
                    return exit_code

            if fault_service == "probe" and fault == "exit-nonzero" and "--attach" in subjects:
                return 23
        case ["rm", "--force", container_id]:
            shutil.rmtree(state / container_id)
        case _:
            raise AssertionError(f"Unexpected engine call: {args}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
