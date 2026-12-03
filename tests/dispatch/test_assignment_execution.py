import asyncio
import hashlib
import io
import json
import os
import select
import signal
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import cast
from zipfile import ZipFile

import httpx
import pytest
from fastmcp import Client
from fastmcp.client.transports import FastMCPTransport
from fastmcp.exceptions import ToolError

from honeyforge.dispatch.actions import main as handle_actions_event
from honeyforge.dispatch.composition import create_application

from .assignment_environment import (
    FIRST_MARKER,
    INSTRUCTIONS,
    AssignmentEnvironment,
    assignment_environment,
    git,
)
from .assignment_task import MARKER, REPORT
from .forgejo_substitute import payload


async def _submit(client: Client[FastMCPTransport], environment: AssignmentEnvironment) -> str:
    submitted = await client.call_tool(
        "submit_assignment",
        {
            "source_id": "source-000",
            "source_commit": environment.pinned,
            "instructions": INSTRUCTIONS,
        },
    )

    assert payload(submitted)["outcome"] == "submitted"
    return cast(str, payload(submitted)["assignment_id"])


def _result_ref(identity: str, environment: AssignmentEnvironment) -> str:
    return f"refs/heads/dispatch/{identity}/{environment.pinned}"


async def test_actions_and_mcp_observe_pinned_input_and_separate_publications(
    tmp_path: Path,
) -> None:
    with assignment_environment(tmp_path) as environment, httpx.Client() as http:
        settings: dict[str, object] = json.loads(environment.config.read_text())
        settings["host_vm"] = "dispatch-host"
        environment.config.write_text(json.dumps(settings))

        async with Client(create_application(environment.config, http)) as client:
            identity = await _submit(client, environment)

        input_path = f"/api/packages/operator/generic/dispatch-input/{identity}/input.json"
        original_input = environment.substitute.inputs[input_path]
        environment.substitute.issues[1]["body"] = '{"instructions":"edited"}'
        original_default = git(environment.remote, "rev-parse", "main")

        assert json.loads(original_input) == {
            "format": 1,
            "assignment_id": identity,
            "dispatch_namespace": f"{environment.origin}/operator/dispatch",
            "issue_number": 1,
            "source_repository": "personal/source-0",
            "source_id": "source-000",
            "source_commit": environment.pinned,
            "instructions": INSTRUCTIONS,
            "host_vm": "dispatch-host",
            "result_repository": "personal/source-0",
            "result_ref": _result_ref(identity, environment),
        }

        outcomes = await asyncio.gather(
            asyncio.to_thread(environment.deliver),
            asyncio.to_thread(environment.deliver),
        )

        assert sorted(outcomes) == ["already_claimed", "handled"]
        assert len(environment.invocations) == 1
        invocation = environment.invocations[0]
        assert invocation["parent"] == environment.pinned
        assert invocation["original_marker"] == FIRST_MARKER
        assert invocation["instructions"] == INSTRUCTIONS
        assert Path(invocation["checkout"]).is_relative_to(tmp_path / "private")
        assert environment.substitute.inputs == {input_path: original_input}
        assert not git(Path(invocation["checkout"]), "for-each-ref", "--format=%(refname)")

        ref = _result_ref(identity, environment)
        head = git(environment.remote, "rev-parse", ref)
        assert head == invocation.get("head")
        assert git(environment.remote, "rev-parse", f"{ref}^") == environment.pinned
        assert git(environment.remote, "show", f"{ref}:marker.txt") + "\n" == MARKER
        assert git(environment.remote, "rev-parse", "main") == original_default

        assert len(environment.substitute.packets) == 1
        path, published = next(iter(environment.substitute.packets.items()))

        with ZipFile(io.BytesIO(published)) as archive:
            assert json.loads(archive.read("receipt.json")) == {
                "assignment_id": identity,
                "source_id": "source-000",
                "source_commit": invocation["parent"],
            }
            assert archive.read("files/report.md").decode() == REPORT
            assert archive.read("files/evidence/051.txt") == b"evidence 51\n"

        assert environment.deliver() == "already_claimed"
        before = (tmp_path / "assignments.sqlite3").read_bytes()
        git_requests = len(environment.substitute.git_requests)
        api_requests = len(environment.substitute.requests)
        query = {"assignment_id": identity}

        async with Client(create_application(environment.config, http)) as client:
            observed = payload(await client.call_tool("get_assignment", query))
            summary = payload(await client.call_tool("get_assignment_result", query))
            assert observed["state"] == "finished"
            assert observed["stop_confirmed"] is True
            assert observed["source_commit"] == invocation["parent"]
            assert summary == {**observed, "view": "summary"}
            assert observed["source"]["status"] == observed["packet"]["status"] == "available"
            assert observed["source"]["head_commit"] == head
            assert observed["source"]["result_ref"] == ref
            assert observed["packet"]["file_count"] == 53
            assert observed["packet"]["artifact_location"] == environment.origin + path
            assert "text" not in summary and "files" not in summary

            source_deadline = datetime.fromisoformat(observed["source"]["retained_until"])
            packet_deadline = datetime.fromisoformat(observed["packet"]["retained_until"])
            assert (packet_deadline - source_deadline).days == 4

        assert (tmp_path / "assignments.sqlite3").read_bytes() == before
        assert all(method == "GET" for method, _ in environment.substitute.requests[api_requests:])
        assert not any(
            "git-receive-pack" in target
            for _, target in environment.substitute.git_requests[git_requests:]
        )
        assert len(environment.invocations) == 1


@pytest.mark.parametrize("failure", ["missing", "wrong-bytes", "read-unconfirmed", "host-changed"])
async def test_frozen_input_failure_never_starts_the_installed_supervisor_task(
    tmp_path: Path, failure: str
) -> None:
    with assignment_environment(tmp_path) as environment, httpx.Client() as http:
        async with Client(create_application(environment.config, http)) as client:
            identity = await _submit(client, environment)

        substitute = environment.substitute
        path = next(iter(substitute.inputs))

        if failure == "missing":
            del substitute.inputs[path]
        elif failure == "wrong-bytes":
            # Even a semantically equivalent JSON file is not the accepted input.
            substitute.inputs[path] += b"\n"
        elif failure == "read-unconfirmed":
            substitute.input_read_status = 503
        else:
            settings: dict[str, object] = json.loads(environment.config.read_text())
            settings["host_vm"] = "different-host"
            environment.config.write_text(json.dumps(settings))

        if failure == "read-unconfirmed":
            with pytest.raises(subprocess.CalledProcessError) as error:
                environment.deliver()

            assert "trusted execution is unavailable" in error.value.stderr
        else:
            assert environment.deliver() == "ignored"

        assert not environment.invocations
        assert not (tmp_path / "private" / identity).exists()
        assert not substitute.git_requests and not substitute.packets


async def test_lost_input_upload_ack_is_not_rescued_by_issue_label_or_readback(
    tmp_path: Path,
) -> None:
    with assignment_environment(tmp_path) as environment, httpx.Client() as http:
        substitute = environment.substitute
        substitute.lose_input_ack = True

        async with Client(create_application(environment.config, http)) as client:
            submitted = await client.call_tool(
                "submit_assignment",
                {
                    "source_id": "source-000",
                    "source_commit": environment.pinned,
                    "instructions": INSTRUCTIONS,
                },
            )

        assert payload(submitted)["outcome"] == "partial"
        assert substitute.creates == 1 and substitute.dispatches == 0
        assert len(substitute.inputs) == 1  # The bytes exist, but intake never confirmed them.
        substitute.issues[1]["labels"] = [{"id": 7}]

        assert environment.deliver() == environment.deliver() == "ignored"
        assert not environment.invocations
        assert not substitute.git_requests and not substitute.packets


async def test_configured_host_launcher_confines_synthetic_task_by_os_access(
    tmp_path: Path,
) -> None:
    with assignment_environment(tmp_path, "isolated") as environment, httpx.Client() as http:
        other_attempt = tmp_path / "private" / "other-attempt"
        other_attempt.mkdir(mode=0o700)
        (other_attempt / "marker").write_bytes(b"other attempt")
        (tmp_path / "transfer-credential").write_bytes(b"synthetic credential")

        async with Client(create_application(environment.config, http)) as client:
            identity = await _submit(client, environment)
            assert environment.deliver() == "handled"
            query = {"assignment_id": identity}
            observed = payload(await client.call_tool("get_assignment", query))

        assert observed["state"] == "finished" and observed["stop_confirmed"] is True
        assert observed["source"]["status"] == observed["packet"]["status"] == "available"
        archive_bytes = next(iter(environment.substitute.packets.values()))

        with ZipFile(io.BytesIO(archive_bytes)) as archive:
            trace = json.loads(archive.read("files/isolation.jsonl"))
            assert archive.read("files/report.md").decode() == REPORT

        denied = {"read": False, "write": False}
        assert trace["access"] == {
            "instructions": {"read": True, "write": False},
            "settings": denied,
            "database": denied,
            "transfer_credential": denied,
            "private_git": denied,
            "other_attempt": denied,
        }
        assert trace["parent"] == environment.pinned
        assert trace["instructions"] == INSTRUCTIONS
        ref = _result_ref(identity, environment)
        assert git(environment.remote, "rev-parse", ref) == trace["head"]
        assert environment.deliver() == "already_claimed"
        assert len(environment.invocations) == 1


async def test_only_the_configured_event_can_claim_and_two_issues_are_independent(
    tmp_path: Path,
) -> None:
    with assignment_environment(tmp_path) as environment, httpx.Client() as http:
        async with Client(create_application(environment.config, http)) as client:
            first = await _submit(client, environment)
            second = await _submit(client, environment)

        for field, value in (
            ("DISPATCH_EVENT_ACTOR", "24"),
            ("DISPATCH_EVENT_REPOSITORY", "untrusted/dispatch"),
            ("DISPATCH_EVENT_LABEL", "8"),
            ("DISPATCH_EVENT_ACTION", "label_cleared"),
        ):
            assert environment.deliver(**{field: value}) == "ignored"

        assert environment.deliver(3) == "ignored"
        environment.substitute.issues[1]["labels"] = []
        assert environment.deliver() == "ignored"
        assert not environment.invocations

        environment.substitute.issues[1]["labels"] = [{"id": 7}]
        assert environment.deliver() == environment.deliver(2) == "handled"
        environment.substitute.issues[1]["labels"] = []
        environment.substitute.issues[1]["labels"] = [{"id": 7}]
        assert environment.deliver() == "already_claimed"
        assert len(environment.invocations) == 2
        assert environment.invocations[0]["checkout"] != environment.invocations[1]["checkout"]
        assert len(environment.substitute.packets) == 2
        assert git(environment.remote, "rev-parse", _result_ref(first, environment))
        assert git(environment.remote, "rev-parse", _result_ref(second, environment))


async def test_new_actions_process_cannot_replay_a_claimed_issue(
    tmp_path: Path,
) -> None:
    with assignment_environment(tmp_path) as environment, httpx.Client() as http:
        async with Client(create_application(environment.config, http)) as client:
            identity = await _submit(client, environment)

        deliveries: list[tuple[int, str]] = []

        for _ in range(2):
            async with environment.start_actions() as runner:
                output, error = await asyncio.wait_for(runner.communicate(), timeout=20)

                assert runner.returncode == 0, error.decode()
                deliveries.append((runner.pid, output.decode().strip()))
                assert len(environment.invocations) == 1

        assert deliveries[0][0] != deliveries[1][0]
        assert [outcome for _, outcome in deliveries] == ["handled", "already_claimed"]
        assert (
            sum(
                method == "PUT" and "/dispatch-result/" in path
                for method, path in environment.substitute.requests
            )
            == 1
        )
        (tmp_path / "actions-processes.json").write_text(json.dumps(deliveries))

        async with Client(create_application(environment.config, http)) as client:
            observed = payload(
                await client.call_tool("get_assignment", {"assignment_id": identity})
            )
            assert observed["state"] == "finished"
            assert observed["source"]["status"] == observed["packet"]["status"] == "available"


@pytest.mark.parametrize(
    "failure,source,packet",
    [
        ("source", "missing", "available"),
        ("source-unreadable", "unknown", "available"),
        ("packet", "available", "missing"),
        ("both", "missing", "missing"),
        ("unavailable", "available", "unknown"),
        ("lost-ack", "available", "available"),
    ],
)
async def test_publication_outcomes_are_independent_and_do_not_retry(
    tmp_path: Path,
    failure: str,
    source: str,
    packet: str,
) -> None:
    with assignment_environment(tmp_path) as environment, httpx.Client() as http:
        substitute = environment.substitute
        substitute.reject_source = failure in ("source", "both")
        substitute.reject_packet = failure in ("packet", "unavailable", "both")
        substitute.packet_read_status = 503 if failure == "unavailable" else None
        substitute.lose_packet_ack = failure == "lost-ack"

        async with Client(create_application(environment.config, http)) as client:
            identity = await _submit(client, environment)
            assert environment.deliver() == "handled"
            substitute.source_status = 503 if failure == "source-unreadable" else 200
            assert environment.deliver() == "already_claimed"
            observed = payload(
                await client.call_tool(
                    "get_assignment",
                    {
                        "assignment_id": identity,
                    },
                )
            )

            assert observed["state"] == "finished"
            assert observed["source"]["status"] == source
            assert observed["packet"]["status"] == packet
            assert observed["source"]["local_recovery"] == "retained"
            assert observed["packet"]["local_recovery"] == "retained"
            assert observed["source"]["head_commit"] == environment.invocations[0].get("head")
            assert observed["packet"]["file_count"] == 53

        work = tmp_path / "private" / identity
        assert (work / "result.zip").is_file()
        assert git(work / "source.git", "rev-parse", "result") == environment.invocations[0].get(
            "head"
        )
        assert len(environment.invocations) == 1
        assert (
            sum(
                method == "PUT" and "/dispatch-result/" in path
                for method, path in substitute.requests
            )
            == 1
        )


async def test_result_pages_respect_utf8_file_limits_and_bind_snapshot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with assignment_environment(tmp_path) as environment, httpx.Client() as http:
        async with Client(create_application(environment.config, http)) as client:
            identity = await _submit(client, environment)
            assert environment.deliver() == "handled"
            report = {"assignment_id": identity, "view": "report"}
            files = {**report, "view": "files"}
            first = payload(await client.call_tool("get_assignment_result", report))
            report_cursor = first["next_cursor"]
            tail = payload(
                await client.call_tool(
                    "get_assignment_result",
                    {
                        **report,
                        "cursor": report_cursor,
                    },
                )
            )

            assert len(first["text"].encode("utf-8")) == 16 * 1024 - 1
            assert tail["text"].startswith("é")
            assert first["text"] + tail["text"] == REPORT
            assert "next_cursor" not in tail

            listed = payload(await client.call_tool("get_assignment_result", files))
            last_files = payload(
                await client.call_tool(
                    "get_assignment_result",
                    {
                        **files,
                        "cursor": listed["next_cursor"],
                    },
                )
            )

            assert len(listed["files"]) == 50
            assert len(last_files["files"]) == 3
            assert last_files["files"][1] == {
                "path": "evidence/051.txt",
                "size_bytes": len(b"evidence 51\n"),
                "artifact_location": listed["packet"]["artifact_location"],
            }
            assert "next_cursor" not in last_files

            for request, cursor in (
                (files, report_cursor),
                (report, report_cursor + "0"),
                (report, "0" + report_cursor),
            ):
                with pytest.raises(ToolError, match="cursor"):
                    await client.call_tool("get_assignment_result", {**request, "cursor": cursor})

            expired = time.time() + 901

            with monkeypatch.context() as clock:
                clock.setattr(time, "time", lambda: expired)

                with pytest.raises(ToolError, match="cursor"):
                    await client.call_tool(
                        "get_assignment_result",
                        {
                            **report,
                            "cursor": report_cursor,
                        },
                    )

            path = next(iter(environment.substitute.packets))
            environment.substitute.packets[path] += b"tampered"
            observed = payload(await client.call_tool("get_assignment_result", report))
            assert observed["packet"]["status"] == "unknown"
            assert "text" not in observed

            with pytest.raises(ToolError, match="cursor"):
                await client.call_tool(
                    "get_assignment_result",
                    {
                        **report,
                        "cursor": report_cursor,
                    },
                )


@pytest.mark.parametrize("mode", ["symlink", "total", "count", "report", "encoding"])
async def test_unsafe_packet_is_not_published_or_deleted(tmp_path: Path, mode: str) -> None:
    with assignment_environment(tmp_path, mode) as environment, httpx.Client() as http:
        async with Client(create_application(environment.config, http)) as client:
            identity = await _submit(client, environment)
            assert environment.deliver() == "handled"
            assert environment.deliver() == "already_claimed"
            observed = payload(
                await client.call_tool(
                    "get_assignment",
                    {
                        "assignment_id": identity,
                    },
                )
            )

            assert observed["state"] == "finished"
            assert observed["source"]["status"] == "available"
            assert observed["packet"]["status"] == "missing"
            assert observed["packet"]["local_recovery"] == "retained"
            assert not any(
                method == "PUT" and "/dispatch-result/" in path
                for method, path in environment.substitute.requests
            )
            assert (tmp_path / "private" / identity / "worker" / "packet" / "report.md").is_file()
            assert len(environment.invocations) == 1


@pytest.mark.parametrize(
    "mode,state,source",
    [("divergent", "finished", "missing"), ("failed", "failed", "available")],
)
async def test_task_state_is_independent_of_readable_output(
    tmp_path: Path,
    mode: str,
    state: str,
    source: str,
) -> None:
    with assignment_environment(tmp_path, mode) as environment, httpx.Client() as http:
        async with Client(create_application(environment.config, http)) as client:
            identity = await _submit(client, environment)
            assert environment.deliver() == "handled"
            observed = payload(
                await client.call_tool(
                    "get_assignment",
                    {
                        "assignment_id": identity,
                    },
                )
            )
            assert observed["stop_confirmed"] is True
            assert observed["state"] == state
            assert observed["source"]["status"] == source
            assert observed["packet"]["status"] == "available"


async def test_cancellation_requests_stop_without_proving_it(tmp_path: Path) -> None:
    with (
        assignment_environment(tmp_path, "hang") as environment,
        httpx.Client() as http,
    ):
        async with Client(create_application(environment.config, http)) as client:
            identity = await _submit(client, environment)

            async with environment.start_actions() as runner:
                for _ in range(500):
                    if environment.invocations:
                        break

                    await asyncio.sleep(0.02)
                else:
                    pytest.fail("Fixture did not start")

                running = payload(
                    await client.call_tool(
                        "get_assignment",
                        {
                            "assignment_id": identity,
                        },
                    )
                )

                assert running["state"] == "running"
                runner.send_signal(signal.SIGTERM)
                output, error = await asyncio.wait_for(runner.communicate(), timeout=10)

                assert runner.returncode == 0, error.decode()
                assert output.decode().strip() == "handled"

            for _ in range(100):
                if (tmp_path / "stop-requested").is_file():
                    break
                await asyncio.sleep(0.02)
            else:
                pytest.fail("Fixture did not receive a stop request")

            observed = payload(
                await client.call_tool(
                    "get_assignment",
                    {
                        "assignment_id": identity,
                    },
                )
            )

            assert observed["state"] == "unknown"
            assert observed["stop_confirmed"] is False

            for output in (observed["source"], observed["packet"]):
                assert output["status"] == "unknown"
                assert output["local_recovery"] == "retained"
                assert "retained_until" not in output
                assert "cleanup is withheld" in output["message"]

            assert (tmp_path / "private" / identity / "worker" / "checkout").is_dir()
            assert environment.deliver() == "already_claimed"
            assert not environment.substitute.packets
        assert len(environment.invocations) == 1


@pytest.mark.parametrize("mode", ["resist-stop", "resist-stop-descendant"])
async def test_cancellation_ends_signal_resistant_owned_processes(
    tmp_path: Path, mode: str
) -> None:
    with assignment_environment(tmp_path, mode) as environment, httpx.Client() as http:
        async with Client(create_application(environment.config, http)) as client:
            identity = await _submit(client, environment)

            async with environment.start_actions() as runner:
                for _ in range(500):
                    if environment.invocations:
                        break

                    await asyncio.sleep(0.02)
                else:
                    pytest.fail("Signal-resistant synthetic process did not start")

                invocation = environment.invocations[0]
                assert "pid" in invocation
                worker = invocation["pid"]
                descriptor = os.pidfd_open(worker)

                try:
                    watcher = select.poll()
                    watcher.register(descriptor, select.POLLIN)
                    runner.send_signal(signal.SIGTERM)
                    output, error = await asyncio.wait_for(runner.communicate(), timeout=10)

                    assert runner.returncode == 0, error.decode()
                    assert output.decode().strip() == "handled"
                    assert await asyncio.to_thread(watcher.poll, 500), (
                        "Signal-resistant process survived supervisor shutdown"
                    )
                finally:
                    try:
                        signal.pidfd_send_signal(descriptor, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    finally:
                        os.close(descriptor)

            observed = payload(
                await client.call_tool("get_assignment", {"assignment_id": identity})
            )

        assert observed["state"] == "unknown" and observed["stop_confirmed"] is False
        assert not environment.substitute.packets
        assert environment.deliver() == "already_claimed"
        assert len(environment.invocations) == 1


async def test_retention_deadline_is_not_deletion_or_permission_to_replay(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with assignment_environment(tmp_path) as environment, httpx.Client() as http:
        async with Client(create_application(environment.config, http)) as client:
            identity = await _submit(client, environment)
            assert environment.deliver() == "handled"
            before = hashlib.sha256((tmp_path / "assignments.sqlite3").read_bytes()).digest()
            source_expired = time.time() + 4 * 86400
            expired = time.time() + 8 * 86400
            handler = signal.getsignal(signal.SIGTERM)

            with monkeypatch.context() as clock:
                clock.setattr(time, "time", lambda: source_expired)
                during_packet_retention = payload(
                    await client.call_tool("get_assignment", {"assignment_id": identity})
                )

            assert during_packet_retention["source"]["local_recovery"] == "retained"
            assert "remains" in during_packet_retention["source"]["message"]
            assert during_packet_retention["packet"]["local_recovery"] == "retained"

            with monkeypatch.context() as clock:
                clock.setattr(time, "time", lambda: expired)

                for key, value in environment.event().items():
                    clock.setenv(key, value)

                try:
                    handle_actions_event()
                finally:
                    signal.signal(signal.SIGTERM, handler)

                observed = payload(
                    await client.call_tool(
                        "get_assignment",
                        {
                            "assignment_id": identity,
                        },
                    )
                )

            assert capsys.readouterr().out.strip() == "already_claimed"
            assert len(environment.invocations) == 1

            for output in (observed["source"], observed["packet"]):
                assert output["status"] == "available"
                assert output["local_recovery"] == "retained"
                assert "remains" in output["message"]

            assert (
                hashlib.sha256((tmp_path / "assignments.sqlite3").read_bytes()).digest() == before
            )
            assert (tmp_path / "private" / identity / "worker" / "checkout").is_dir()
