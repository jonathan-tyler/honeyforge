import os
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import cast

from pydantic import ValidationError

from .._core.attempt_records import Attempt, ExecutionUnavailable


class SqliteAttemptRecords:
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
                "CREATE TABLE IF NOT EXISTS assignment_attempts ("
                "issue_number INTEGER PRIMARY KEY, assignment_id TEXT UNIQUE NOT NULL, "
                "observation_json TEXT NOT NULL)"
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
            raise ExecutionUnavailable("Attempt storage unavailable") from None
        finally:
            if connection is not None:
                connection.close()

    def claim(self, attempt: Attempt) -> bool:
        with self._connection() as connection:
            result = connection.execute(
                "INSERT INTO assignment_attempts VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                (
                    attempt.issue_number,
                    attempt.assignment_id,
                    attempt.model_dump_json(),
                ),
            )
            return result.rowcount == 1

    def save_attempt(self, attempt: Attempt) -> None:
        with self._connection() as connection:
            result = connection.execute(
                "UPDATE assignment_attempts SET observation_json = ? "
                "WHERE issue_number = ? AND assignment_id = ?",
                (
                    attempt.model_dump_json(),
                    attempt.issue_number,
                    attempt.assignment_id,
                ),
            )

            if result.rowcount != 1:
                raise ExecutionUnavailable("Assignment claim could not be verified")

    def read_attempt(self, assignment_id: str) -> Attempt | None:
        with self._connection(readonly=True) as connection:
            row = connection.execute(
                "SELECT observation_json FROM assignment_attempts WHERE assignment_id = ?",
                (assignment_id,),
            ).fetchone()

        if row is None:
            return None

        try:
            return Attempt.model_validate_json(cast(str, row[0]))
        except ValidationError:
            raise ExecutionUnavailable("Attempt observation unreadable") from None

    def claims(self) -> tuple[tuple[str, int], ...]:
        with self._connection(readonly=True) as connection:
            # Only durable claims can select candidates; directory names cannot.
            rows = connection.execute(
                "SELECT assignment_id, issue_number FROM assignment_attempts ORDER BY issue_number"
            ).fetchall()

        return tuple(cast(list[tuple[str, int]], rows))
