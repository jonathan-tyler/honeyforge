"""CI/CD runner proof using sibling subjects and owned disposable synthetic state."""

import argparse
import json
import platform
import re
import signal
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
from engine import COMMAND, preflight

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT.parent / "output/attention-inbox/runtime"
RECORDS: list[dict[str, object]] = []


def interrupted(signum: int, _frame: object) -> None:
    raise SystemExit(128 + signum)


def engine(*arguments: str, expected_exit: int = 0) -> str:
    started = datetime.now(UTC).isoformat()
    timer = time.monotonic()
    result = subprocess.run(
        [*COMMAND, *arguments],
        check=False,
        text=True,
        capture_output=True,
        timeout=600 if arguments[0] == "build" else 120,
    )

    log = OUTPUT / f"runtime-command-{len(RECORDS) + 1}.log"

    log.write_text(result.stdout + result.stderr, encoding="utf-8")
    RECORDS.append(
        {
            "command": [*COMMAND, *arguments],
            "started": started,
            "finished": datetime.now(UTC).isoformat(),
            "elapsed_seconds": round(time.monotonic() - timer, 3),
            "exit_status": result.returncode,
            "expected_exit": expected_exit,
            "log": str(log.relative_to(ROOT.parent)),
        }
    )

    (OUTPUT / "runtime-commands.json").write_text(
        json.dumps(RECORDS, indent=2) + "\n", encoding="utf-8"
    )

    if result.returncode != expected_exit:
        raise RuntimeError(f"Podman exited {result.returncode}; expected {expected_exit}: {log}")

    return (
        result.stdout + (result.stderr if arguments[0] == "logs" or expected_exit else "")
    ).strip()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--result", required=True)
    parser.add_argument("--resource-prefix", default="attention-proof")
    args = parser.parse_args()

    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", args.resource_prefix):
        parser.error("--resource-prefix requires 1–40 lowercase letters, digits or hyphens")

    OUTPUT.mkdir(parents=True, exist_ok=True)

    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()

    assert revision == args.result

    def checkpoint() -> None:
        assert (
            subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
            == revision
        )
        assert (
            subprocess.check_output(
                ["git", "status", "--porcelain=v1", "--untracked-files=all"], cwd=ROOT, text=True
            )
            == ""
        )

    checkpoint()
    engine_identity = preflight()
    runner = json.loads(engine("inspect", platform.node()))[0]

    assert runner["Config"]["Hostname"] == platform.node()
    assert runner["State"]["Running"] is True

    if runner["HostConfig"]["NetworkMode"] != "bridge":
        raise ValueError("Run runtime proof inside the fresh CI/CD bridge-network subject")

    checkout = [mount for mount in runner["Mounts"] if mount["Destination"] == str(ROOT.parent)]

    assert len(checkout) == 1 and checkout[0]["Type"] == "bind" and checkout[0]["RW"]

    prefix = args.resource_prefix + "-" + uuid4().hex[:12]
    runtime = prefix + "-runtime"
    test_image = prefix + "-test"
    service = prefix + "-service"
    volume = prefix + "-data"
    network = prefix + "-network"
    containers: list[str] = []
    resources: list[tuple[str, str]] = []
    report: dict[str, object] = {
        "revision": revision,
        "started": datetime.now(UTC).isoformat(),
        "resource_prefix": prefix,
        "initial_worktree": "clean",
        "outcome": "failed",
        "checks": [],
        "engine": engine_identity,
        "runner": {"id": runner["Id"], "checkout": checkout[0]},
        "connectivity": "Sibling and runner HTTP on an owned network; no loopback assumption",
        "build_context": "Client-side capability directory streamed by Podman remote; no binds",
    }

    checks: list[str] = []
    retained_resources: list[dict[str, object]] = []
    stopped_services: list[dict[str, object]] = []
    report["checks"] = checks
    report["retained_resources"] = retained_resources
    report["stopped_services"] = stopped_services
    runner_connected = False

    def test_container(*arguments: str, expected_exit: int = 0) -> str:
        name = prefix + "-check-" + str(len(RECORDS))

        containers.append(name)
        return engine("run", "--rm", "--name", name, *arguments, expected_exit=expected_exit)

    def snapshot() -> str:
        return test_container(
            "--network",
            network,
            "--entrypoint",
            "/opt/attention/bin/python",
            test_image,
            "/checks/snapshot.py",
        )

    def stop_service() -> None:
        engine("stop", service)
        stopped = json.loads(engine("inspect", service))[0]

        assert stopped["State"]["Running"] is False
        assert stopped["State"]["Status"] in ("exited", "stopped")

        stopped_services.append({"id": stopped["Id"], "state": stopped["State"]})
        engine("rm", service)
        containers.remove(service)

    try:
        for target, image in [("runtime", runtime), ("test", test_image)]:
            engine(
                "build",
                "--no-cache",
                "--platform",
                "linux/amd64",
                "-f",
                str(ROOT / "runtime/Containerfile"),
                "--ignorefile",
                str(ROOT / ".containerignore"),
                "--target",
                target,
                "-t",
                image,
                str(ROOT),
            )

            resources.append(("image", image))

        report["images"] = {
            target: json.loads(engine("image", "inspect", image))[0]["Id"]
            for target, image in [("runtime", runtime), ("test", test_image)]
        }

        engine("network", "create", network)
        resources.append(("network", network))
        engine("network", "connect", network, runner["Id"])
        runner_connected = True
        engine("volume", "create", volume)
        resources.append(("volume", volume))

        def start(data_volume: str = volume) -> None:
            containers.append(service)
            container_id = engine(
                "run",
                "-d",
                "--name",
                service,
                "--network",
                network,
                "--network-alias",
                "attention",
                "--read-only",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                "--publish",
                "127.0.0.1::8080",
                "--volume",
                data_volume + ":/data",
                "--env",
                "ATTENTION_PUBLISH_TOKEN=disposable-publisher",
                "--env",
                "ATTENTION_TRIAGE_TOKEN=disposable-reader",
                "--env",
                "ATTENTION_ALLOWED_HOSTS=attention:8080,127.0.0.1:8080",
                runtime,
            )

            # Save exact service identities before any dependent requests.
            identity_path = OUTPUT / (prefix + "-service-ids.log")

            with identity_path.open("a", encoding="utf-8") as identities:
                identities.write(container_id + "\n")

            mapping = engine("port", service, "8080/tcp")

            assert mapping.startswith("127.0.0.1:") and "\n" not in mapping
            snapshot()

        start()
        test_container(
            "--network",
            network,
            "--env",
            "ATTENTION_TEST_URL=http://attention:8080",
            test_image,
        )

        checks.append("Official MCP/full HTTP records, validation, grants, retries and concurrency")
        before = snapshot()
        identity = json.loads(engine("inspect", service))[0]
        address = identity["NetworkSettings"]["Networks"][network]["IPAddress"]

        with httpx.Client(
            base_url=f"http://{address}:8080",
            headers={"Host": "attention:8080", "Authorization": "Bearer disposable-reader"},
            timeout=15,
            trust_env=False,
        ) as client:
            response = client.get("/api/v1/snapshot")

            response.raise_for_status()
            assert response.json() == json.loads(before)

        report["runner_reachability"] = {
            "runner_id": runner["Id"],
            "service_id": identity["Id"],
            "network": network,
            "address": address,
            "host": "attention:8080",
            "oracle": "Runner HTTP snapshot equals sibling public snapshot",
            "status_code": 200,
        }

        checks.append("Runner-to-installed-service HTTP over the exact owned network")

        assert identity["Config"]["User"] == "65532:65532"
        assert identity["HostConfig"]["PortBindings"]["8080/tcp"][0]["HostIp"] == "127.0.0.1"
        assert identity["HostConfig"]["ReadonlyRootfs"] is True
        assert any(mount["Destination"] == "/data" and mount["RW"] for mount in identity["Mounts"])

        report["runtime_identity"] = {
            "container_id": identity["Id"],
            "image_id": identity["Image"],
            "user": identity["Config"]["User"],
            "port_bindings": identity["HostConfig"]["PortBindings"],
            "mounts": identity["Mounts"],
            "readonly_rootfs": identity["HostConfig"]["ReadonlyRootfs"],
        }

        (OUTPUT / "runtime-before.json").write_text(before + "\n", encoding="utf-8")

        for operation in ["apply", "remove"]:
            test_container(
                "--network",
                "none",
                "--volume",
                volume + ":/data",
                "--entrypoint",
                "/opt/attention/bin/python",
                test_image,
                "/checks/storage_fault.py",
                operation,
            )

            if operation == "apply":
                test_container(
                    "--network",
                    network,
                    "--env",
                    "ATTENTION_TEST_URL=http://attention:8080",
                    "--env",
                    "ATTENTION_TEST_STORAGE_FAILURE=1",
                    test_image,
                    "-k",
                    "storage_failure",
                )

        assert snapshot() == before
        checks.append("Injected save failure: explicit error, no receipt and no partial group/item")
        logs = engine("logs", service)

        assert all(
            value not in logs
            for value in ["disposable-publisher", "disposable-reader", "Synthetic"]
        )
        engine("restart", service)

        assert json.loads(snapshot()) == json.loads(before)
        checks.append("Same-subject restart retains the complete public snapshot")
        stop_service()
        start()

        assert json.loads(before) == json.loads(snapshot())
        checks.append("Same-volume service recreation retains the complete public snapshot")

        (OUTPUT / "runtime-after.json").write_text(snapshot() + "\n", encoding="utf-8")

        stop_service()
        backup_volume = prefix + "-backup"
        restored_volume = prefix + "-restored"

        for data_volume in [backup_volume, restored_volume]:
            engine("volume", "create", data_volume)
            resources.append(("volume", data_volume))

        def transfer(operation: str, source: str, target: str, expected_exit: int = 0) -> str:
            return test_container(
                "--network",
                "none",
                "--volume",
                source + ":/source:ro",
                "--volume",
                target + ":/data",
                "--entrypoint",
                "/opt/attention/bin/python",
                test_image,
                "/checks/state_transfer.py",
                operation,
                "--source-db",
                "/source/attention.sqlite",
                "--destination-dir",
                "/data",
                "--service-stopped",
                expected_exit=expected_exit,
            )

        assert json.loads(transfer("backup", volume, backup_volume)) == {
            "result": "backup_complete"
        }
        assert json.loads(transfer("restore", backup_volume, restored_volume)) == {
            "result": "restore_complete"
        }

        for nonempty in [volume, restored_volume]:
            refused = transfer("restore", backup_volume, nonempty, expected_exit=1)

            assert json.loads(refused) == {"error": "destination_not_empty"}

        for data_volume, label in [(volume, "original"), (restored_volume, "restored")]:
            start(data_volume)
            observed = snapshot()

            assert json.loads(observed) == json.loads(before)
            (OUTPUT / f"runtime-recovery-{label}.json").write_text(
                observed + "\n", encoding="utf-8"
            )
            stop_service()

        report["recovery"] = {
            "original_volume": volume,
            "backup_volume": backup_volume,
            "restored_volume": restored_volume,
            "original_snapshot": str((OUTPUT / "runtime-before.json").relative_to(ROOT.parent)),
            "observed_original": str(
                (OUTPUT / "runtime-recovery-original.json").relative_to(ROOT.parent)
            ),
            "observed_restored": str(
                (OUTPUT / "runtime-recovery-restored.json").relative_to(ROOT.parent)
            ),
            "nonempty_restore": "refused for original and restored targets before restart",
        }

        checks.append(
            "Stopped backup/empty-target restore and rejected nonempty restore "
            "preserve full public snapshots"
        )

        for configured in [
            [],
            ["ATTENTION_PUBLISH_TOKEN=disposable-publisher"],
            ["ATTENTION_TRIAGE_TOKEN=disposable-reader"],
            ["ATTENTION_PUBLISH_TOKEN=", "ATTENTION_TRIAGE_TOKEN=disposable-reader"],
            ["ATTENTION_PUBLISH_TOKEN=disposable-publisher", "ATTENTION_TRIAGE_TOKEN="],
            ["ATTENTION_PUBLISH_TOKEN=equal", "ATTENTION_TRIAGE_TOKEN=equal"],
            [
                "ATTENTION_DB_PATH=/missing/attention.sqlite",
                "ATTENTION_PUBLISH_TOKEN=disposable-publisher",
                "ATTENTION_TRIAGE_TOKEN=disposable-reader",
            ],
        ]:
            extra = [argument for value in configured for argument in ("--env", value)]
            name = prefix + "-startup-" + str(len(RECORDS))

            containers.append(name)
            failed = engine(
                "run",
                "--rm",
                "--name",
                name,
                "--network",
                "none",
                *extra,
                runtime,
                expected_exit=1,
            )

            assert failed == '{"error": "startup_failed"}'

        checks.append("Missing/empty/equal grants and unavailable startup storage fail closed")
        checkpoint()
        report["outcome"] = "passed"
        print(
            "Runtime MCP/HTTP, triage, loopback, failures, recreation and stopped recovery passed"
        )
    finally:
        active_failure = sys.exc_info()[0] is not None
        cleanup_errors: list[str] = []

        for name in reversed(containers):
            try:
                engine("rm", "-f", "--ignore", name)
                engine("container", "exists", name, expected_exit=1)
            except Exception as error:
                cleanup_errors.append(f"container {name}: {error}")

        for kind, name in reversed(resources):
            try:
                if kind == "network":
                    if runner_connected:
                        engine("network", "disconnect", network, runner["Id"])
                        runner_connected = False

                    engine(kind, "rm", name)
                    engine(kind, "exists", name, expected_exit=1)
                else:
                    identity = json.loads(engine(kind, "inspect", name))[0]
                    fields = (
                        ("Id", "Digest", "RepoTags") if kind == "image" else ("Name", "CreatedAt")
                    )

                    retained_resources.append(
                        {
                            "kind": kind,
                            "name": name,
                            "identity": {field: identity[field] for field in fields},
                        }
                    )
            except Exception as error:
                cleanup_errors.append(f"{kind} {name}: {error}")

        report["finished"] = datetime.now(UTC).isoformat()
        report["cleanup"] = {
            "containers": containers,
            "resources": resources,
            "errors": cleanup_errors,
            "outcome": "failed"
            if cleanup_errors
            else "disposable subjects/network absent; images/state retained",
        }

        if cleanup_errors:
            report["outcome"] = "failed"

        report["post_head"] = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip()
        report["post_worktree"] = subprocess.check_output(
            ["git", "status", "--porcelain=v1", "--untracked-files=all"], cwd=ROOT, text=True
        )

        (OUTPUT / "runtime-proof.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8"
        )

        if cleanup_errors and not active_failure:
            raise RuntimeError("Owned resource cleanup failed; inspect runtime-proof.json")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    main()
