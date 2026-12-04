import io
import json
import sys
from pathlib import Path
from typing import cast
from zipfile import ZipFile

import httpx
import pytest
from fastmcp import Client
from fastmcp.client.transports import ClientTransport, StdioTransport

from honeyforge.dispatch.mcp_server import create_application

from .assignment_environment import (
    FIRST_MARKER,
    INSTRUCTIONS,
    AssignmentEnvironment,
    assignment_environment,
    git,
)
from .assignment_task import MARKER, REPORT
from .dev_container_substitute import DevContainerSubstitute
from .forgejo_substitute import payload


def enable(environment: AssignmentEnvironment, mode: str) -> DevContainerSubstitute:
    cli = DevContainerSubstitute.install(environment.directory / "cli-substitute", mode)
    settings: dict[str, object] = json.loads(environment.config.read_text())
    settings["local_dev_container"] = cli.config
    environment.config.write_text(json.dumps(settings))

    return cli


async def submit[T: ClientTransport](
    client: Client[T],
    environment: AssignmentEnvironment,
    execution_id: str | None,
) -> dict[str, object]:
    arguments = {
        "source_id": "source-000",
        "source_commit": environment.pinned,
        "instructions": INSTRUCTIONS,
    }

    if execution_id is not None:
        arguments["execution_id"] = execution_id

    return payload(await client.call_tool("submit_assignment", arguments))


@pytest.mark.parametrize("execution_id", [None, "host-vm", "test-podman"])
async def test_selected_and_default_execution_publish_pinned_outputs(
    tmp_path: Path,
    execution_id: str | None,
) -> None:
    with assignment_environment(tmp_path) as environment:
        cli = enable(environment, "success")
        transport = StdioTransport(
            str(Path(sys.executable).parent / "honeyforge-dispatch"),
            [],
            env={"HONEYFORGE_DISPATCH_CONFIG": str(environment.config)},
            cwd=str(tmp_path),
        )

        async with Client(transport, timeout=15) as client:
            options = payload(await client.call_tool("get_dispatch_options"))
            assert options["default_execution_id"] == "host-vm"
            assert options["executions"] == [
                {"execution_id": "host-vm", "kind": "host-vm"},
                {"execution_id": "test-podman", "kind": "local-podman-dev-container"},
            ]

            result = await submit(client, environment, execution_id)
            assert result["outcome"] == "submitted"
            identity = cast(str, result["assignment_id"])

            staged = next(iter(environment.substitute.inputs.values()))
            frozen = json.loads(staged)

            assert frozen["instructions"].encode() == INSTRUCTIONS.encode()
            assert frozen["source_commit"] == environment.pinned

            if execution_id == "test-podman":
                assert frozen["format"] == 2
                assert frozen["execution"] == {
                    "execution_id": execution_id,
                    "kind": "local-podman-dev-container",
                }
            else:
                assert frozen["format"] == 1 and frozen["host_vm"] == "host-vm"

            environment.substitute.issues[1]["body"] = "not the immutable instructions"

            assert (
                environment.deliver(
                    FORGEJO_TOKEN="synthetic-supervisor-only",
                    DOCKER_HOST="unix:///nonexistent/synthetic.sock",
                )
                == "handled"
            )
            assert environment.deliver() == "already_claimed"
            assert len(environment.invocations) == 1

            invocation = environment.invocations[0]
            assert invocation["parent"] == environment.pinned
            assert invocation["original_marker"] == FIRST_MARKER
            assert invocation["instructions"].encode() == INSTRUCTIONS.encode()

            if execution_id == "test-podman":
                assert (cli.root / "entered").exists()
                assert (cli.root / "stop-target").read_text() == cli.state["Id"]
                assert cli.state["State"] == {"Status": "exited", "Running": False, "Pid": 0}
            else:
                assert not (cli.root / "state.json").exists()

            ref = f"refs/heads/dispatch/{identity}/{environment.pinned}"
            assert git(environment.remote, "rev-parse", f"{ref}^") == environment.pinned
            assert git(environment.remote, "show", f"{ref}:marker.txt") + "\n" == MARKER
            assert len(environment.substitute.packets) == 1

            with ZipFile(
                io.BytesIO(next(iter(environment.substitute.packets.values())))
            ) as archive:
                assert archive.read("files/report.md") == REPORT.encode()
                assert archive.read("files/evidence/051.txt") == b"evidence 51\n"
                assert json.loads(archive.read("receipt.json"))["assignment_id"] == identity

            observed = payload(
                await client.call_tool("get_assignment", {"assignment_id": identity})
            )
            summary = payload(
                await client.call_tool("get_assignment_result", {"assignment_id": identity})
            )

            assert observed["state"] == "finished"
            assert observed["stop_confirmed"] is True
            assert summary["source"]["head_commit"] == git(environment.remote, "rev-parse", ref)
            assert summary["source"]["status"] == summary["packet"]["status"] == "available"


@pytest.mark.parametrize("rejected_channel", ["source", "packet"])
async def test_local_execution_publishes_each_channel_independently(
    tmp_path: Path,
    rejected_channel: str,
) -> None:
    with assignment_environment(tmp_path) as environment, httpx.Client() as http:
        cli = enable(environment, "success")
        substitute = environment.substitute
        substitute.reject_source = rejected_channel == "source"
        substitute.reject_packet = rejected_channel == "packet"

        async with Client(create_application(environment.config, http)) as client:
            submission = await submit(client, environment, "test-podman")
            assert submission["outcome"] == "submitted"
            identity = cast(str, submission["assignment_id"])

            assert environment.deliver() == "handled"
            assert not cast(dict[str, object], cli.state["State"])["Running"]
            assert len(environment.invocations) == 1

            observed = payload(
                await client.call_tool("get_assignment", {"assignment_id": identity})
            )

            assert observed["state"] == "finished"
            assert observed["stop_confirmed"] is True
            assert observed[rejected_channel]["status"] == "missing"
            available = "packet" if rejected_channel == "source" else "source"
            assert observed[available]["status"] == "available"


async def test_unknown_or_disabled_execution_is_rejected_without_forgejo_writes(
    tmp_path: Path,
) -> None:
    with assignment_environment(tmp_path) as environment, httpx.Client() as http:
        async with Client(create_application(environment.config, http)) as client:
            options = payload(await client.call_tool("get_dispatch_options"))
            assert options["executions"] == [{"execution_id": "host-vm", "kind": "host-vm"}]
            assert (await submit(client, environment, "test-podman"))["outcome"] == "rejected"

        enable(environment, "success")

        async with Client(create_application(environment.config, http)) as client:
            assert (await submit(client, environment, "not-configured"))["outcome"] == "rejected"

        assert not environment.substitute.requests


@pytest.mark.parametrize("invalid", ["missing-supervisor", "duplicate-id"])
def test_invalid_local_choice_configuration_prevents_startup(tmp_path: Path, invalid: str) -> None:
    with assignment_environment(tmp_path) as environment, httpx.Client() as http:
        enable(environment, "success")
        settings: dict[str, object] = json.loads(environment.config.read_text())

        if invalid == "missing-supervisor":
            del settings["execution"]
        else:
            settings["host_vm"] = "test-podman"

        environment.config.write_text(json.dumps(settings))

        with pytest.raises(ValueError, match="configuration is invalid"):
            create_application(environment.config, http)

        assert not environment.substitute.requests


@pytest.mark.parametrize("failure", ["disabled", "unavailable", "rebound", "wrong-bytes"])
async def test_queued_local_choice_cannot_run_on_a_different_or_unavailable_destination(
    tmp_path: Path,
    failure: str,
) -> None:
    with assignment_environment(tmp_path) as environment, httpx.Client() as http:
        cli = enable(environment, failure)

        async with Client(create_application(environment.config, http)) as client:
            submission = await submit(client, environment, "test-podman")
            assert submission["outcome"] == "submitted"

        settings: dict[str, object] = json.loads(environment.config.read_text())

        if failure in ("disabled", "rebound"):
            del settings["local_dev_container"]

            if failure == "rebound":
                settings["host_vm"] = "test-podman"

            environment.config.write_text(json.dumps(settings))
        elif failure == "wrong-bytes":
            path = next(iter(environment.substitute.inputs))
            environment.substitute.inputs[path] += b"\n"

        identity = cast(str, submission["assignment_id"])

        assert environment.deliver() == "ignored"
        assert not environment.invocations
        assert not (cli.root / "state.json").exists()
        assert not (tmp_path / "private" / identity).exists()
        assert not environment.substitute.git_requests


@pytest.mark.parametrize(
    ("failure", "spawned", "task_ran", "stopped", "state"),
    [
        ("launch-failure", False, False, True, "unknown"),
        ("wrong-identity", False, False, True, "unknown"),
        ("writable-input", False, False, True, "unknown"),
        ("extra-mount", False, False, True, "unknown"),
        ("entry-failure", True, False, True, "failed"),
        ("unconfirmed-stop", True, True, False, "unknown"),
    ],
)
async def test_launch_entry_and_stop_failures_withhold_outputs_and_never_fall_back(
    tmp_path: Path,
    failure: str,
    spawned: bool,
    task_ran: bool,
    stopped: bool,
    state: str,
) -> None:
    with assignment_environment(tmp_path) as environment, httpx.Client() as http:
        cli = enable(environment, failure)

        async with Client(create_application(environment.config, http)) as client:
            submission = await submit(client, environment, "test-podman")
            assert submission["outcome"] == "submitted"
            identity = cast(str, submission["assignment_id"])

            assert environment.deliver() == "handled"
            assert environment.deliver() == "already_claimed"
            assert (cli.root / "entered").exists() is spawned
            assert len(environment.invocations) == int(task_ran)
            assert (cli.root / "stop-target").read_text() == cli.state["Id"]
            engine_state = cast(dict[str, object], cli.state["State"])
            assert engine_state["Running"] is not stopped
            assert not git(environment.remote, "for-each-ref", "refs/heads/dispatch")
            assert not environment.substitute.packets

            observed = payload(
                await client.call_tool("get_assignment", {"assignment_id": identity})
            )
            assert observed["state"] == state
            assert observed["stop_confirmed"] is (stopped and spawned)
            assert observed["source"]["status"] != "available"
            assert observed["packet"]["status"] != "available"
