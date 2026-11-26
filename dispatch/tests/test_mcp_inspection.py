import hashlib
import time
from pathlib import Path

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from .forgejo_substitute import (
    COMMIT,
    INSTRUCTIONS,
    ForgejoSubstitute,
    application,
    payload,
    write_settings,
)


async def test_source_pages_bind_snapshot_and_reject_changed_or_restarted_cursors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    substitute = ForgejoSubstitute()
    config = write_settings(tmp_path, source_count=103)
    server, http = application(config, substitute)

    with http:
        async with Client(server) as client:
            first = await client.call_tool("get_dispatch_options")
            assert len(payload(first)["sources"]) == 50
            cursor = payload(first)["next_cursor"]
            second = await client.call_tool("get_dispatch_options", {"cursor": cursor})
            third = await client.call_tool(
                "get_dispatch_options",
                {
                    "cursor": payload(second)["next_cursor"],
                },
            )

            assert len(payload(second)["sources"]) == 50
            assert len(payload(third)["sources"]) == 3
            assert "next_cursor" not in payload(third)
            identifiers = [
                item["source_id"]
                for page in (first, second, third)
                for item in payload(page)["sources"]
            ]
            assert len(set(identifiers)) == 103

            with pytest.raises(ToolError, match="cursor"):
                await client.call_tool("get_dispatch_options", {"cursor": cursor + "x"})

            future = time.time() + 901

            with monkeypatch.context() as clock:
                clock.setattr(time, "time", lambda: future)

                with pytest.raises(ToolError, match="cursor"):
                    await client.call_tool("get_dispatch_options", {"cursor": cursor})

    restarted, http = application(config, substitute)

    with http:
        async with Client(restarted) as client:
            with pytest.raises(ToolError, match="cursor"):
                await client.call_tool("get_dispatch_options", {"cursor": cursor})

    assert substitute.requests == []


async def test_all_inspection_is_read_only_and_output_not_ready(tmp_path: Path) -> None:
    substitute = ForgejoSubstitute()
    server, http = application(write_settings(tmp_path), substitute)

    with http:
        async with Client(server) as client:
            submitted = await client.call_tool(
                "submit_assignment",
                {
                    "source_id": "source-000",
                    "source_commit": COMMIT,
                    "instructions": INSTRUCTIONS,
                },
            )

            identity = payload(submitted)["assignment_id"]
            database = tmp_path / "assignments.sqlite3"
            before = hashlib.sha256(database.read_bytes()).hexdigest()
            writes_before = (substitute.creates, substitute.dispatches)
            request_count = len(substitute.requests)

            await client.call_tool("get_dispatch_options")
            observed = await client.call_tool(
                "get_assignment", {"assignment_id": identity}
            )
            assert payload(observed)["state"] == "waiting"
            assert payload(observed)["stop_confirmed"] is False

            for view in ("summary", "report", "files"):
                result = await client.call_tool(
                    "get_assignment_result",
                    {
                        "assignment_id": identity,
                        "view": view,
                    },
                )

                assert payload(result)["source"] == payload(observed)["source"]
                assert payload(result)["packet"] == payload(observed)["packet"]
                assert "text" not in payload(result)
                assert "files" not in payload(result)
                assert "next_cursor" not in payload(result)

                for output in (payload(result)["source"], payload(result)["packet"]):
                    assert output["status"] == "not_ready"
                    assert output["local_recovery"] == "not_ready"
                    assert "retained_until" not in output
                    assert "cleanup is withheld" in output["message"]

            for view in ("summary", "report", "files"):
                with pytest.raises(ToolError, match="cursor"):
                    await client.call_tool(
                        "get_assignment_result",
                        {
                            "assignment_id": identity,
                            "view": view,
                            "cursor": "invalid",
                        },
                    )

            with pytest.raises(ToolError):
                await client.call_tool(
                    "get_assignment_result",
                    {
                        "assignment_id": identity,
                        "view": "../../secret",
                    },
                )

            assert hashlib.sha256(database.read_bytes()).hexdigest() == before
            assert (substitute.creates, substitute.dispatches) == writes_before
            assert all(
                method == "GET" for method, _ in substitute.requests[request_count:]
            )


@pytest.mark.parametrize("status", [404, 401, 403, 503])
async def test_backend_failure_never_becomes_authoritative_absence(
    tmp_path: Path, status: int
) -> None:
    substitute = ForgejoSubstitute()
    server, http = application(write_settings(tmp_path), substitute)

    with http:
        async with Client(server) as client:
            result = await client.call_tool(
                "submit_assignment",
                {
                    "source_id": "source-000",
                    "source_commit": COMMIT,
                    "instructions": INSTRUCTIONS,
                },
            )

            substitute.read_status = status
            observation = await client.call_tool(
                "get_assignment",
                {
                    "assignment_id": payload(result)["assignment_id"],
                },
            )

            assert payload(observation)["state"] == "unknown"

            with pytest.raises(ToolError, match="not_found"):
                await client.call_tool("get_assignment", {"assignment_id": "0" * 32})

            database = tmp_path / "assignments.sqlite3"
            database.rename(tmp_path / "unavailable.sqlite3")

            with pytest.raises(ToolError, match="unavailable"):
                await client.call_tool(
                    "get_assignment",
                    {
                        "assignment_id": payload(result)["assignment_id"],
                    },
                )

            assert not database.exists()

    assert substitute.creates == substitute.dispatches == 1
