import os
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import cast

from pydantic import ValidationError

from .._core.assignment_contracts import AssignmentSubmission
from .._core.assignment_records import AssignmentNotFound, AssignmentRecord, AssignmentUnavailable


class SqliteAssignmentRecords:
    def __init__(self, database: Path) -> None:
        self._database = database.resolve()

        try:
            descriptor = os.open(database, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(descriptor)

        with self._connection() as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS assignments ("
                "assignment_id TEXT PRIMARY KEY, submission_json TEXT NOT NULL, "
                "issue_number INTEGER, dispatch_confirmed INTEGER NOT NULL DEFAULT 0)"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS assignment_bindings ("
                "assignment_id TEXT PRIMARY KEY, source_repository TEXT NOT NULL, "
                "dispatch_namespace TEXT NOT NULL)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS assignments_issue ON assignments(issue_number)"
            )

    @contextmanager
    def _connection(self, *, readonly: bool = False) -> Generator[sqlite3.Connection]:
        connection: sqlite3.Connection | None = None

        try:
            connection = sqlite3.connect(
                self._database.as_uri() + ("?mode=ro" if readonly else "?mode=rw"),
                uri=True,
                timeout=5,
            )

            with connection:
                yield connection
        except sqlite3.Error:
            raise AssignmentUnavailable("Assignment storage unavailable") from None
        finally:
            if connection is not None:
                connection.close()

    def preserve(self, record: AssignmentRecord) -> None:
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO assignments (assignment_id, submission_json) VALUES (?, ?)",
                (record.assignment_id, record.submission.model_dump_json()),
            )

            if record.source_repository is not None and record.dispatch_namespace is not None:
                connection.execute(
                    "INSERT INTO assignment_bindings VALUES (?, ?, ?)",
                    (
                        record.assignment_id,
                        record.source_repository,
                        record.dispatch_namespace,
                    ),
                )

    def bind_issue(self, assignment_id: str, issue_number: int) -> None:
        with self._connection() as connection:
            connection.execute(
                "UPDATE assignments SET issue_number = ? WHERE assignment_id = ?",
                (issue_number, assignment_id),
            )

    def confirm_dispatch(self, assignment_id: str) -> None:
        with self._connection() as connection:
            connection.execute(
                "UPDATE assignments SET dispatch_confirmed = 1 WHERE assignment_id = ?",
                (assignment_id,),
            )

    def read(self, assignment_id: str) -> AssignmentRecord:
        record = self._lookup("a.assignment_id = ?", (assignment_id,))

        if record is None:
            raise AssignmentNotFound("not_found")

        return record

    def for_issue(self, issue_number: int) -> AssignmentRecord | None:
        return self._lookup("a.issue_number = ?", (issue_number,))

    def for_claim(
        self, assignment_id: str, issue_number: int, namespace: str
    ) -> AssignmentRecord | None:
        return self._lookup(
            "a.assignment_id = ? AND a.issue_number = ? AND b.dispatch_namespace = ?",
            (assignment_id, issue_number, namespace),
        )

    def _lookup(self, predicate: str, keys: tuple[str | int, ...]) -> AssignmentRecord | None:
        with self._connection(readonly=True) as connection:
            rows = connection.execute(
                "SELECT a.assignment_id, a.submission_json, a.issue_number, "
                "a.dispatch_confirmed, b.source_repository, b.dispatch_namespace "
                "FROM assignments AS a LEFT JOIN assignment_bindings AS b "
                f"ON a.assignment_id = b.assignment_id WHERE {predicate} LIMIT 2",
                keys,
            ).fetchall()

        if not rows:
            return None

        if len(rows) != 1:
            raise AssignmentUnavailable("Assignment issue binding is ambiguous")

        # The fixed local schema supplies these SQLite column types.
        assignment_id, submission_json, issue_number, confirmed, source, namespace = cast(
            tuple[str, str, int | None, int, str | None, str | None], rows[0]
        )

        try:
            submission = AssignmentSubmission.model_validate_json(submission_json)
        except ValidationError:
            raise AssignmentUnavailable("Assignment storage unreadable") from None

        return AssignmentRecord(
            assignment_id, submission, issue_number, bool(confirmed), source, namespace
        )
