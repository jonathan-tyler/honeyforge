import json
import sqlite3
from contextlib import closing
from pathlib import Path

import httpx
from fastmcp import Client

from honeyforge.dispatch.composition import create_application

from .assignment_environment import INSTRUCTIONS, assignment_environment
from .forgejo_substitute import payload


async def test_preexisting_claim_remains_inspectable_and_cannot_run_again(tmp_path: Path) -> None:
    identity = "1234567890abcdef" * 2
    database = tmp_path / "assignments.sqlite3"

    with assignment_environment(tmp_path) as env, httpx.Client() as http:
        # Seed the previously shipped SQLite and observation format independently of composition.
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.executescript(
                """
                CREATE TABLE assignments (
                    assignment_id TEXT PRIMARY KEY, submission_json TEXT NOT NULL,
                    issue_number INTEGER, dispatch_confirmed INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE assignment_bindings (
                    assignment_id TEXT PRIMARY KEY, source_repository TEXT NOT NULL,
                    dispatch_namespace TEXT NOT NULL
                );
                CREATE TABLE assignment_attempts (
                    issue_number INTEGER PRIMARY KEY, assignment_id TEXT UNIQUE NOT NULL,
                    observation_json TEXT NOT NULL
                );
                CREATE INDEX assignments_issue ON assignments(issue_number);
                """
            )

            submission = {
                "source_id": "source-000",
                "source_commit": env.pinned,
                "instructions": INSTRUCTIONS,
            }

            attempt = {
                "assignment_id": identity,
                "issue_number": 1,
                "repository": "personal/source-0",
                "state": "finished",
                "started_at": 1.0,
                "stopped_at": 2.0,
                "collected": True,
            }

            connection.execute(
                "INSERT INTO assignments VALUES (?, ?, 1, 1)",
                (identity, json.dumps(submission)),
            )
            connection.execute(
                "INSERT INTO assignment_bindings VALUES (?, ?, ?)",
                (identity, "personal/source-0", f"{env.origin}/operator/dispatch"),
            )
            connection.execute(
                "INSERT INTO assignment_attempts VALUES (1, ?, ?)",
                (identity, json.dumps(attempt)),
            )

        env.substitute.issues[1] = {
            "number": 1,
            "body": "Edited after dispatch",
            "labels": [{"id": 7}],
        }

        before = database.read_bytes()

        async with Client(create_application(env.config, http)) as client:
            observed = payload(
                await client.call_tool("get_assignment", {"assignment_id": identity})
            )

            assert observed["source_commit"] == env.pinned
            assert observed["state"] == "finished"
            assert observed["stop_confirmed"] is True
            assert observed["source"]["status"] == observed["packet"]["status"] == "missing"

        assert env.deliver() == "already_claimed"
        assert not env.invocations
        assert database.read_bytes() == before
