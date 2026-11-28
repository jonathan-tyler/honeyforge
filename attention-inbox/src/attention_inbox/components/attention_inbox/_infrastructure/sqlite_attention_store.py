import sqlite3
from collections.abc import Generator
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, cast
from uuid import uuid4

from .._core.publication import (
    AttentionGroup,
    AttentionImportance,
    AttentionInboxEntry,
    AttentionInboxError,
    AttentionKind,
    AttentionPublication,
    AttentionPublicationReceipt,
    AttentionSnapshot,
)


class SqliteAttentionStore:
    def __init__(self, path: Path) -> None:
        self._path = path

        with self._transaction(write=True) as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS attention_groups ("
                "group_key TEXT PRIMARY KEY, group_label TEXT NOT NULL, "
                "importance TEXT NOT NULL DEFAULT 'medium')"
            )

            columns = {row[1] for row in connection.execute("PRAGMA table_info(attention_groups)")}

            if "importance" not in columns:
                connection.execute(
                    "ALTER TABLE attention_groups ADD COLUMN "
                    "importance TEXT NOT NULL DEFAULT 'medium'"
                )

            connection.execute(
                "CREATE TABLE IF NOT EXISTS attention_items ("
                "item_id TEXT PRIMARY KEY, group_key TEXT NOT NULL "
                "REFERENCES attention_groups(group_key), kind TEXT NOT NULL, "
                "description TEXT NOT NULL, source_label TEXT, context_path TEXT, "
                "received_at TEXT NOT NULL, seen INTEGER NOT NULL DEFAULT 0, "
                "actioned INTEGER NOT NULL DEFAULT 0)"
            )

            # Fail startup rather than accepting an incompatible existing database.
            connection.execute(
                "SELECT group_key, group_label, importance FROM attention_groups LIMIT 0"
            )
            connection.execute("SELECT " + self._columns + " FROM attention_items LIMIT 0")

    _columns = (
        "item_id, group_key, kind, description, source_label, context_path, "
        "received_at, seen, actioned"
    )

    @contextmanager
    def _transaction(self, *, write: bool = False) -> Generator[sqlite3.Connection]:
        try:
            with closing(
                sqlite3.connect(self._path, timeout=10, isolation_level=None)
            ) as connection:
                connection.execute("PRAGMA foreign_keys=ON")
                connection.execute("PRAGMA synchronous=FULL")
                connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")

                try:
                    yield connection
                    connection.commit()
                except BaseException:
                    connection.rollback()
                    raise
        except (sqlite3.Error, OSError):
            raise AttentionInboxError("storage_unavailable") from None

    def save(self, publication: AttentionPublication) -> AttentionPublicationReceipt:
        with self._transaction(write=True) as connection:
            receipt = AttentionPublicationReceipt(
                str(uuid4()),
                datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z"),
            )

            connection.execute(
                "INSERT INTO attention_groups (group_key, group_label) VALUES (?, ?) "
                "ON CONFLICT(group_key) DO NOTHING",
                (publication.group_key, publication.group_label),
            )

            connection.execute(
                "INSERT INTO attention_items "
                "(item_id, group_key, kind, description, source_label, context_path, received_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    receipt.item_id,
                    publication.group_key,
                    publication.kind,
                    publication.description,
                    publication.source_label,
                    publication.context_path,
                    receipt.received_at,
                ),
            )

        return receipt

    def snapshot(self) -> AttentionSnapshot:
        with self._transaction() as connection:
            entries = connection.execute(
                "SELECT " + self._columns + " FROM attention_items ORDER BY received_at, item_id"
            ).fetchall()

            groups = connection.execute(
                "SELECT group_key, group_label, importance FROM attention_groups ORDER BY group_key"
            ).fetchall()

            return AttentionSnapshot(
                tuple(self._entry(row) for row in entries),
                tuple(AttentionGroup(*row) for row in groups),
            )

    def get_entry(self, item_id: str) -> AttentionInboxEntry | None:
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT " + self._columns + " FROM attention_items WHERE item_id = ?", (item_id,)
            ).fetchone()

            return self._entry(row) if row else None

    def set_marker(
        self, item_id: str, marker: Literal["seen", "actioned"], value: bool
    ) -> AttentionInboxEntry:
        with self._transaction(write=True) as connection:
            # Only closed, component-owned column names enter this statement.
            changed = connection.execute(
                f"UPDATE attention_items SET {marker} = ? WHERE item_id = ?", (value, item_id)
            )

            if changed.rowcount == 0:
                raise AttentionInboxError("not_found")

            row = connection.execute(
                "SELECT " + self._columns + " FROM attention_items WHERE item_id = ?", (item_id,)
            ).fetchone()

            entry = self._entry(row)

        return entry

    def set_importance(self, group_key: str, importance: AttentionImportance) -> AttentionGroup:
        with self._transaction(write=True) as connection:
            changed = connection.execute(
                "UPDATE attention_groups SET importance = ? WHERE group_key = ?",
                (importance, group_key),
            )

            if changed.rowcount == 0:
                raise AttentionInboxError("not_found")

            row = connection.execute(
                "SELECT group_key, group_label, importance "
                "FROM attention_groups WHERE group_key = ?",
                (group_key,),
            ).fetchone()

            group = AttentionGroup(*row)

        return group

    @staticmethod
    def _entry(row: tuple[object, ...]) -> AttentionInboxEntry:
        # SQLite's untyped rows follow the explicit SELECT column order and owned schema.
        fields = cast(
            tuple[str, str, AttentionKind, str, str | None, str | None, str, int, int], row
        )

        return AttentionInboxEntry(*fields[:7], seen=bool(fields[7]), actioned=bool(fields[8]))
