import json
import sqlite3
from pathlib import Path

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from .forgejo_substitute import (
    COMMIT,
    INSTRUCTIONS,
    Failure,
    ForgejoSubstitute,
    application,
    payload,
    write_settings,
)


async def test_exact_four_self_describing_tools_and_strict_arguments(
    tmp_path: Path,
) -> None:
    substitute = ForgejoSubstitute()
    server, http = application(write_settings(tmp_path), substitute)

    with http:
        async with Client(server) as client:
            tools = {tool.name: tool for tool in await client.list_tools()}
            assert set(tools) == {
                "get_dispatch_options",
                "submit_assignment",
                "get_assignment",
                "get_assignment_result",
            }

            for name, tool in tools.items():
                assert tool.description
                assert tool.outputSchema
                assert tool.inputSchema.get("additionalProperties") is False
                assert tool.annotations is not None
                assert tool.annotations.readOnlyHint is (name != "submit_assignment")

            with pytest.raises(ToolError):
                await client.call_tool(
                    "submit_assignment",
                    {
                        "source_id": "source-000",
                        "source_commit": COMMIT,
                        "instructions": INSTRUCTIONS,
                        "command": "untrusted override",
                    },
                )

    assert substitute.creates == substitute.dispatches == 0


async def test_original_input_survives_issue_edit_and_restart(tmp_path: Path) -> None:
    substitute = ForgejoSubstitute()
    config = write_settings(tmp_path)
    server, http = application(config, substitute)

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

            assert payload(result)["outcome"] == "submitted"
            assignment_id = payload(result)["assignment_id"]

    assert substitute.creates == substitute.dispatches == 1
    substitute.issues[1]["body"] = "edited issue instructions"
    restarted, http = application(config, substitute)

    with http:
        async with Client(restarted) as client:
            observed = await client.call_tool(
                "get_assignment",
                {
                    "assignment_id": assignment_id,
                },
            )

            assert payload(observed)["source_commit"] == COMMIT
            assert payload(observed)["source_id"] == "source-000"
            assert payload(observed)["state"] == "waiting"

    # Independent durable-storage oracle is intentionally authorized for fixed input.
    with sqlite3.connect(tmp_path / "assignments.sqlite3") as database:
        row = database.execute(
            "SELECT submission_json FROM assignments WHERE assignment_id = ?",
            (assignment_id,),
        ).fetchone()

    assert json.loads(row[0]) == {
        "source_id": "source-000",
        "source_commit": COMMIT,
        "instructions": INSTRUCTIONS,
    }

    assert substitute.creates == substitute.dispatches == 1


@pytest.mark.parametrize(
    "failure", ["timeout", "malformed", "denied", "server", "redirect"]
)
async def test_ambiguous_create_never_retries_and_identity_is_inspectable(
    tmp_path: Path, failure: Failure
) -> None:
    substitute = ForgejoSubstitute(create_failure=failure)
    config = write_settings(tmp_path)
    server, http = application(config, substitute)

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

            assert payload(result)["outcome"] == "unknown"
            assert "substitute-private-token" not in str(result)
            identity = payload(result)["assignment_id"]

            for _ in range(3):
                observation = await client.call_tool(
                    "get_assignment",
                    {
                        "assignment_id": identity,
                    },
                )

                assert payload(observation)["state"] == "unknown"

    restarted, http = application(config, substitute)

    with http:
        async with Client(restarted) as client:
            observation = await client.call_tool(
                "get_assignment",
                {
                    "assignment_id": identity,
                },
            )

            assert payload(observation)["assignment_id"] == identity

            deliberate = await client.call_tool(
                "submit_assignment",
                {
                    "source_id": "source-000",
                    "source_commit": COMMIT,
                    "instructions": INSTRUCTIONS,
                },
            )

            assert payload(deliberate)["assignment_id"] != identity

    assert substitute.creates == 2
    assert substitute.dispatches == 0
    assert len(substitute.issues) == 2


@pytest.mark.parametrize(
    "failure", ["timeout", "malformed", "denied", "server", "redirect"]
)
async def test_unconfirmed_dispatch_keeps_issue_and_never_repeats_write(
    tmp_path: Path, failure: Failure
) -> None:
    substitute = ForgejoSubstitute(dispatch_failure=failure)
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

            assert payload(result)["outcome"] == "partial"
            assert "substitute-private-token" not in str(result)

            observed = await client.call_tool(
                "get_assignment",
                {
                    "assignment_id": payload(result)["assignment_id"],
                },
            )

            assert payload(observed)["state"] == "waiting"
            assert payload(observed)["stop_confirmed"] is False

    assert substitute.creates == substitute.dispatches == 1
    assert len(substitute.issues) == 1


@pytest.mark.parametrize("instructions", ["", "   ", "é" * 32769, "a" * 65537])
async def test_invalid_instructions_never_create(
    tmp_path: Path, instructions: str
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
                    "instructions": instructions,
                },
                raise_on_error=False,
            )

            assert result.is_error or payload(result)["outcome"] == "rejected"

    assert substitute.creates == substitute.dispatches == 0


@pytest.mark.parametrize("commit", ["main", "c7c0bce", "C" * 40, "g" * 40])
async def test_nonimmutable_commit_rejected(tmp_path: Path, commit: str) -> None:
    substitute = ForgejoSubstitute()
    server, http = application(write_settings(tmp_path), substitute)

    with http:
        async with Client(server) as client:
            with pytest.raises(ToolError):
                await client.call_tool(
                    "submit_assignment",
                    {
                        "source_id": "source-000",
                        "source_commit": commit,
                        "instructions": INSTRUCTIONS,
                    },
                )

    assert substitute.requests == []


async def test_maximum_utf8_instructions_and_separate_submits(tmp_path: Path) -> None:
    substitute = ForgejoSubstitute()
    server, http = application(write_settings(tmp_path), substitute)

    with http:
        async with Client(server) as client:
            identities: set[str] = set()

            for _ in range(2):
                result = await client.call_tool(
                    "submit_assignment",
                    {
                        "source_id": "source-000",
                        "source_commit": COMMIT,
                        "instructions": "é" * 32768,
                    },
                )

                assert payload(result)["outcome"] == "submitted"
                identities.add(payload(result)["assignment_id"])

    assert len(identities) == 2
    assert substitute.creates == substitute.dispatches == 2


@pytest.mark.parametrize(
    "source,status",
    [
        ("unconfigured", 200),
        ("source-000", 404),
        ("source-000", 503),
        ("source-000", 403),
    ],
)
async def test_unpermitted_or_unverified_sources_reject_before_create(
    tmp_path: Path, source: str, status: int
) -> None:
    substitute = ForgejoSubstitute(source_status=status)
    server, http = application(write_settings(tmp_path), substitute)

    with http:
        async with Client(server) as client:
            result = await client.call_tool(
                "submit_assignment",
                {
                    "source_id": source,
                    "source_commit": COMMIT,
                    "instructions": INSTRUCTIONS,
                },
            )

            assert payload(result)["outcome"] == "rejected"
            assert "assignment_id" not in payload(result)

    assert substitute.creates == substitute.dispatches == 0


async def test_unavailable_durable_storage_rejects_before_create(
    tmp_path: Path,
) -> None:
    substitute = ForgejoSubstitute()
    server, http = application(write_settings(tmp_path), substitute)
    (tmp_path / "assignments.sqlite3").rename(tmp_path / "unavailable.sqlite3")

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

            assert payload(result)["outcome"] == "rejected"

    assert substitute.creates == substitute.dispatches == 0
    assert not (tmp_path / "assignments.sqlite3").exists()
