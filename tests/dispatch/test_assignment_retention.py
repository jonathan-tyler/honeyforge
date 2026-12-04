import json
import signal
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastmcp import Client
from fastmcp.client.transports import FastMCPTransport
from fastmcp.exceptions import ToolError

from honeyforge.components.executions import ExecutionUnavailable
from honeyforge.dispatch.actions import main as handle_issue
from honeyforge.dispatch.composition import create_components
from honeyforge.dispatch.maintenance import main as run_scheduled_maintenance
from honeyforge.dispatch.mcp_server import create_application

from .assignment_environment import INSTRUCTIONS, AssignmentEnvironment, assignment_environment, git
from .forgejo_substitute import payload

STOP = datetime(2025, 5, 2, 11, 30, tzinfo=UTC).timestamp()
THREE_DAYS = 3 * 86400
SEVEN_DAYS = 7 * 86400


async def _submit(client: Client[FastMCPTransport], env: AssignmentEnvironment) -> str:
    response = await client.call_tool(
        "submit_assignment",
        {"source_id": "source-000", "source_commit": env.pinned, "instructions": INSTRUCTIONS},
    )

    assert payload(response)["outcome"] == "submitted"
    return cast(str, payload(response)["assignment_id"])


def _finish(env: AssignmentEnvironment, monkeypatch: pytest.MonkeyPatch) -> None:
    handler = signal.getsignal(signal.SIGTERM)

    with monkeypatch.context() as fixture:
        fixture.setattr(time, "time", lambda: STOP)

        for key, value in env.event().items():
            fixture.setenv(key, value)

        try:
            handle_issue()
        finally:
            signal.signal(signal.SIGTERM, handler)


def _enable_exclusive_packets(env: AssignmentEnvironment) -> None:
    settings = json.loads(env.config.read_text())
    settings["execution"]["exclusive_packet_namespace"] = True
    env.config.write_text(json.dumps(settings))


def _maintain(env: AssignmentEnvironment, monkeypatch: pytest.MonkeyPatch, when: float) -> None:
    with monkeypatch.context() as fixture:
        fixture.setattr(time, "time", lambda: when)
        fixture.setenv("HONEYFORGE_DISPATCH_CONFIG", str(env.config))
        fixture.setenv("DISPATCH_MAINTENANCE_EVENT", "schedule")
        fixture.setenv("DISPATCH_MAINTENANCE_REPOSITORY", "operator/dispatch")
        run_scheduled_maintenance()


async def test_exact_deadlines_preserve_claim_and_published_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with assignment_environment(tmp_path) as env, httpx.Client() as http:
        _enable_exclusive_packets(env)

        async with Client(create_application(env.config, http)) as client:
            identity = await _submit(client, env)

        _finish(env, monkeypatch)
        query = {"assignment_id": identity}
        run = tmp_path / "private" / identity
        checkout = run / "worker" / "checkout"
        local_report = run / "worker" / "packet" / "report.md"
        archive = run / "result.zip"
        ref = f"refs/heads/dispatch/{identity}/{env.pinned}"
        head = git(env.remote, "rev-parse", ref)
        packet_path = next(iter(env.substitute.packets))
        original_packet = env.substitute.packets[packet_path]
        original_inputs = dict(env.substitute.inputs)
        unrelated = run / "keep.txt"
        unrelated.write_bytes(b"unrelated local data")
        other_package = packet_path.removesuffix("result.zip") + "other.zip"
        env.substitute.packets[other_package] = b"another package member"

        assignments, executions = create_components(env.config, http)

        with pytest.raises(ExecutionUnavailable, match="not configured"):
            executions.expire_results(assignments.claimed_target)

        _maintain(env, monkeypatch, STOP + THREE_DAYS - 1)
        assert checkout.is_dir() and (run / "source.git").is_dir()
        assert local_report.is_file() and archive.read_bytes() == original_packet
        assert not any(method == "DELETE" for method, _ in env.substitute.requests)

        _maintain(env, monkeypatch, STOP + THREE_DAYS)
        assert not checkout.exists() and not (run / "source.git").exists()
        assert local_report.is_file() and archive.read_bytes() == original_packet
        assert env.substitute.packets[packet_path] == original_packet
        assert git(env.remote, "rev-parse", ref) == head

        async with Client(create_application(env.config, http)) as client:
            observed = payload(await client.call_tool("get_assignment", query))
            assert observed["source"]["local_recovery"] == "expired"
            assert observed["source"]["status"] == "available"
            assert observed["source"]["retained_until"] == "2025-05-05T11:30:00+00:00"
            before_expiry = payload(
                await client.call_tool("get_assignment_result", {**query, "view": "report"})
            )
            assert before_expiry["packet"]["status"] == "available"
            assert local_report.read_text().startswith(before_expiry["text"])

            _maintain(env, monkeypatch, STOP + SEVEN_DAYS - 1)
            assert local_report.is_file() and packet_path in env.substitute.packets

            _maintain(env, monkeypatch, STOP + SEVEN_DAYS)
            assert not local_report.exists() and not archive.exists()
            assert packet_path not in env.substitute.packets
            assert env.substitute.packets[other_package] == b"another package member"
            assert unrelated.read_bytes() == b"unrelated local data"
            assert (run / "worker" / "instructions").read_text() == INSTRUCTIONS
            assert git(env.remote, "rev-parse", ref) == head

            observed = payload(await client.call_tool("get_assignment", query))
            after_expiry = payload(
                await client.call_tool("get_assignment_result", {**query, "view": "report"})
            )
            assert observed["packet"]["status"] == observed["packet"]["local_recovery"] == "expired"
            assert observed["packet"]["artifact_location"] == env.origin + packet_path
            assert observed["packet"]["file_count"] == before_expiry["packet"]["file_count"]
            assert after_expiry == {**observed, "view": "report"}

            with pytest.raises(ToolError, match="cursor"):
                await client.call_tool(
                    "get_assignment_result",
                    {**query, "view": "report", "cursor": before_expiry["next_cursor"]},
                )

        _maintain(env, monkeypatch, STOP + SEVEN_DAYS + 1)
        assert [
            (method, target) for method, target in env.substitute.requests if method == "DELETE"
        ] == [("DELETE", packet_path)]
        assert original_inputs and env.substitute.inputs == original_inputs
        assert env.deliver() == "already_claimed"
        assert len(env.invocations) == 1


@pytest.mark.parametrize("failure", ["delete-error", "survives-ack", "unmanaged", "replaced"])
async def test_remote_expiry_requires_exclusive_namespace_exact_receipt_and_observed_absence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    with assignment_environment(tmp_path) as env, httpx.Client() as http:
        if failure != "unmanaged":
            _enable_exclusive_packets(env)

        async with Client(create_application(env.config, http)) as client:
            identity = await _submit(client, env)

        _finish(env, monkeypatch)
        packet_path = next(iter(env.substitute.packets))
        env.substitute.packet_delete_status = 503 if failure == "delete-error" else None
        env.substitute.keep_deleted_packet = failure == "survives-ack"

        if failure == "replaced":
            env.substitute.packets[packet_path] = b"unrelated replacement bytes"

        original = env.substitute.packets[packet_path]
        _maintain(env, monkeypatch, STOP + SEVEN_DAYS)

        assert env.substitute.packets[packet_path] == original
        deletes = [target for method, target in env.substitute.requests if method == "DELETE"]
        assert deletes == ([packet_path] if failure in ("delete-error", "survives-ack") else [])

        async with Client(create_application(env.config, http)) as client:
            observed = payload(
                await client.call_tool("get_assignment", {"assignment_id": identity})
            )

        assert observed["packet"]["status"] == ("unknown" if failure == "replaced" else "available")
        assert observed["packet"]["local_recovery"] == "expired"
        assert len(env.invocations) == 1


async def test_unrelated_checkout_and_failed_local_deletion_are_not_reported_expired(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with assignment_environment(tmp_path) as env, httpx.Client() as http:
        env.substitute.reject_source = True

        async with Client(create_application(env.config, http)) as client:
            identity = await _submit(client, env)

        _finish(env, monkeypatch)
        run = tmp_path / "private" / identity
        checkout = run / "worker" / "checkout"
        unrelated = tmp_path / "unrelated"
        unrelated.mkdir()
        sentinel = unrelated / "must-keep"
        sentinel.write_bytes(b"untouched")
        checkout.rename(run / "previous-checkout")
        checkout.symlink_to(unrelated, target_is_directory=True)
        bare = run / "source.git"
        bare.chmod(0o500)

        try:
            _maintain(env, monkeypatch, STOP + THREE_DAYS)
            assert checkout.is_symlink() and sentinel.read_bytes() == b"untouched"
            assert bare.is_dir()

            async with Client(create_application(env.config, http)) as client:
                observed = payload(
                    await client.call_tool("get_assignment", {"assignment_id": identity})
                )

            assert observed["source"]["status"] == "missing"
            assert observed["source"]["local_recovery"] == "retained"
            assert observed["packet"]["status"] == "available"

            bare.chmod(0o700)
            _maintain(env, monkeypatch, STOP + THREE_DAYS + 1)
            assert checkout.is_symlink() and sentinel.read_bytes() == b"untouched"
            assert not bare.exists()

            async with Client(create_application(env.config, http)) as client:
                observed = payload(
                    await client.call_tool("get_assignment", {"assignment_id": identity})
                )

            assert observed["source"]["local_recovery"] == "unknown"
            assert env.deliver() == "already_claimed"
            assert len(env.invocations) == 1
        finally:
            if bare.exists():
                bare.chmod(0o700)


async def test_unconfirmed_stop_never_expires(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with assignment_environment(tmp_path, "hang") as env, httpx.Client() as http:
        _enable_exclusive_packets(env)
        wait = subprocess.Popen[bytes].wait

        def expire_task_wait(process: subprocess.Popen[bytes], timeout: float | None = None) -> int:
            if isinstance(process.args, list) and "--packet" in process.args:
                # Timeout is an observation from the OS process boundary, not a confirmed stop.
                raise subprocess.TimeoutExpired(process.args, timeout or 0)

            return wait(process, timeout=timeout)

        async with Client(create_application(env.config, http)) as client:
            identity = await _submit(client, env)

        with monkeypatch.context() as fixture:
            fixture.setattr(subprocess.Popen, "wait", expire_task_wait)
            _finish(env, fixture)

        _maintain(env, monkeypatch, STOP + SEVEN_DAYS)
        assert (tmp_path / "private" / identity / "worker" / "checkout").is_dir()
        assert not any(method == "DELETE" for method, _ in env.substitute.requests)

        async with Client(create_application(env.config, http)) as client:
            observed = payload(
                await client.call_tool("get_assignment", {"assignment_id": identity})
            )

        assert observed["state"] == "unknown"
        assert not observed["stop_confirmed"]
        assert "retained_until" not in observed["source"]
        assert "cleanup is withheld" in observed["source"]["message"]
        assert env.deliver() == "already_claimed"


async def test_readable_packet_outlives_unpublished_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with assignment_environment(tmp_path) as env, httpx.Client() as http:
        env.substitute.reject_source = True

        async with Client(create_application(env.config, http)) as client:
            identity = await _submit(client, env)
            _finish(env, monkeypatch)
            query = {"assignment_id": identity, "view": "report"}
            before = payload(await client.call_tool("get_assignment_result", query))
            assert before["source"]["status"] == "missing"
            assert before["source"]["local_recovery"] == "retained"

            run = tmp_path / "private" / identity
            head = git(run / "source.git", "rev-parse", "result")
            _maintain(env, monkeypatch, STOP + THREE_DAYS - 1)
            assert git(run / "source.git", "rev-parse", "result") == head

            _maintain(env, monkeypatch, STOP + THREE_DAYS)
            result = payload(await client.call_tool("get_assignment_result", query))
            assert not (run / "source.git").exists()
            assert not (run / "worker" / "checkout").exists()
            assert result["source"]["status"] == "missing"
            assert result["source"]["local_recovery"] == "expired"
            assert result["source"]["head_commit"] == head
            assert result["packet"]["status"] == "available"
            assert result["text"] == before["text"]


def test_maintenance_entrypoint_refuses_unscheduled_and_wrong_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with assignment_environment(tmp_path) as env:
        monkeypatch.setenv("HONEYFORGE_DISPATCH_CONFIG", str(env.config))
        monkeypatch.setenv("DISPATCH_MAINTENANCE_EVENT", "issues")
        run_scheduled_maintenance()
        assert capsys.readouterr().out.strip() == "ignored"

        monkeypatch.setenv("DISPATCH_MAINTENANCE_EVENT", "schedule")
        monkeypatch.setenv("DISPATCH_MAINTENANCE_REPOSITORY", "other/dispatch")

        with pytest.raises(SystemExit, match="maintenance is unavailable"):
            run_scheduled_maintenance()

        assert not env.substitute.requests
        assert not env.invocations
        assert not (tmp_path / "assignments.sqlite3").exists()
