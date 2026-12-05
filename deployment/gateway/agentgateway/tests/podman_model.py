#!/usr/bin/env python3
"""Model the Podman command boundary without running an engine or workload."""

import json
import os
import sys
from pathlib import Path

OWNER = "io.honeyforge.agentgateway.proof"
ROLE = "com.docker.compose.service"
CONTAINERS = {
    "gateway": "1" * 64,
    "mcp-upstream": "2" * 64,
    "model-upstream": "3" * 64,
    "excluded-upstream": "4" * 64,
    "probe": "5" * 64,
}
NETWORKS = {"routes": "a" * 64, "excluded": "b" * 64}


def container_readback(
    state: Path, project: str, service: str, container_id: str, fault: str
) -> dict[str, object]:
    oci = state / container_id / "userdata" / "config.json"
    assert oci.is_file(), "effective readback requested before initialization"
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
    hosts = str(oci.parent / "hosts")
    hostname = str(oci.parent / "hostname")
    resolv_conf = str(oci.parent / "resolv.conf")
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
            "source": str(oci.parent / ".containerenv"),
            "destination": "/run/.containerenv",
            "type": "bind",
            "options": ["ro"],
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

    spec = {
        "root": {"readonly": True},
        "linux": {"namespaces": [{"type": "network", "path": netns}]},
        "mounts": mounts,
    }
    oci.write_text(json.dumps(spec))

    return {
        "Id": "f" * 64 if fault == "wrong-id" else container_id,
        "Name": f"{project}_{service}_1",
        "OCIConfigPath": "" if fault == "missing-oci" else str(oci),
        "HostsPath": hosts,
        "HostnamePath": hostname,
        "ResolvConfPath": resolv_conf,
        "State": {"Status": "initialized", "Running": False},
        "HostConfig": {"PortBindings": {}},
        "Config": {"Labels": {OWNER: project, ROLE: service}},
        "Mounts": [{"Type": "bind", "Source": source, "Destination": destination, "RW": False}],
        "NetworkSettings": {"SandboxKey": netns, "Networks": attachments},
    }


def model_network(
    args: list[str], state: Path, project: str, network_names: dict[str, str], fault: str
) -> int:
    action = args[0]
    ids = list(network_names.values())

    if action == "create":
        assert "--internal" in args and f"{OWNER}={project}" in args
        (state / network_names[args[-1]]).touch()

    if action == "ls":
        print("\n".join(network_id for network_id in ids if (state / network_id).exists()))

    if action == "inspect":
        print(
            json.dumps(
                [
                    {
                        "id": network_id,
                        "name": name,
                        "internal": fault != "nonprivate" or not name.endswith("_routes"),
                        "driver": "bridge",
                        "labels": {OWNER: project},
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


def main() -> int:
    args = [arg for arg in sys.argv[1:] if arg not in {"--remote=false", ""}]
    state = Path(os.environ["MODEL_DIR"])
    project = os.environ["AGENTGATEWAY_FIXTURE_PROJECT"]
    fault_service, _, fault = os.environ["MODEL_FAULT"].partition(":")
    names = {f"{project}_{role}_1": container_id for role, container_id in CONTAINERS.items()}
    network_names = {f"{project}_{role}": network_id for role, network_id in NETWORKS.items()}

    with (state / "calls.jsonl").open("a") as log:
        _ = log.write(json.dumps(args) + "\n")

    match args:
        case ["--version"]:
            print("podman version 5.8.0")
        case ["ps", *_] if "json" in args:
            print("[]")
        case ["ps", *_]:
            print("\n".join(key for key in CONTAINERS.values() if (state / key).exists()))
        case ["network", *network_args]:
            issue = fault if fault_service == "network" else ""

            if network_args[0] == "exists":
                target = network_args[-1]
                return int(not (state / network_names.get(target, target)).exists())

            return model_network(network_args, state, project, network_names, issue)
        case ["container", "exists", target]:
            return int(not (state / names.get(target, target)).exists())
        case ["create", *_]:
            name = next(arg.removeprefix("--name=") for arg in args if arg.startswith("--name="))
            assert "--pull=never" in args and "--image-volume=ignore" in args
            assert f"{OWNER}={project}" in args
            (state / names[name]).mkdir()
        case ["container", "inspect", "--format", "{{.Id}}", name]:
            container_id = names[name]
            assert (state / container_id).is_dir()
            print(container_id)
        case [
            "container",
            "inspect",
            "--format",
            "{{.State.Status}} {{.State.ExitCode}}",
            container_id,
        ]:
            assert container_id == CONTAINERS["probe"]
            print("running 0" if fault == "unfinished" else "exited 0")
        case ["container", "init", container_id]:
            assert (state / container_id).is_dir()
            bundle = state / container_id / "userdata"
            bundle.mkdir()
            (bundle / "config.json").touch()
        case ["container", "inspect", container_id]:
            service = next(role for role, key in CONTAINERS.items() if key == container_id)
            issue = fault if fault_service == service else ""
            print(json.dumps([container_readback(state, project, service, container_id, issue)]))
        case ["start", *subjects]:
            assert all(
                (state / key / "userdata" / "config.json").exists()
                for key in subjects
                if key != "--attach"
            )

            if fault_service == "probe" and fault == "exit-nonzero" and "--attach" in subjects:
                return 23
        case ["rm", "--force", container_id]:
            bundle = state / container_id / "userdata"

            if bundle.exists():
                (bundle / "config.json").unlink()
                bundle.rmdir()

            (state / container_id).rmdir()
        case _:
            raise AssertionError(f"Unexpected engine call: {args}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
