import os
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import cast

from pydantic import ValidationError

from .._core.assignment_records import (
    AssignmentNotFound,
    AssignmentRecord,
    DispatchUnavailable,
)
from .._core.dispatch_contracts import AssignmentSubmission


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
            raise DispatchUnavailable("Assignment storage unavailable") from None
        finally:
            if connection is not None:
                connection.close()

    def preserve(self, record: AssignmentRecord) -> None:
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO assignments (assignment_id, submission_json) "
                "VALUES (?, ?)",
                (record.assignment_id, record.submission.model_dump_json()),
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
        with self._connection(readonly=True) as connection:
            row = connection.execute(
                "SELECT submission_json, issue_number, dispatch_confirmed "
                "FROM assignments WHERE assignment_id = ?",
                (assignment_id,),
            ).fetchone()

        if row is None:
            raise AssignmentNotFound("not_found")

        # The fixed local schema supplies these SQLite column types.
        submission_json, issue_number, confirmed = cast(
            tuple[str, int | None, int], row
        )

        try:
            submission = AssignmentSubmission.model_validate_json(submission_json)
        except ValidationError:
            raise DispatchUnavailable("Assignment storage unreadable") from None

        return AssignmentRecord(
            assignment_id, submission, issue_number, bool(confirmed)
        )
