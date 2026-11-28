import sqlite3
from pathlib import Path

import pytest

from attention_inbox.components.attention_inbox import AttentionInboxError
from attention_inbox.components.attention_inbox.attention_inbox_component_factories import (
    create_sqlite_attention_inbox_component,
)


def test_reconstruction_retains_state_and_failed_save_is_atomic(tmp_path: Path) -> None:
    path = tmp_path / "attention.sqlite"
    component = create_sqlite_attention_inbox_component(path)
    accepted = component.publish(
        {"group_key": "old", "group_label": "First", "kind": "notice", "description": "Saved"}
    )

    # A database-level fault after group insertion exercises rollback, not a mock store.
    with sqlite3.connect(path) as database:
        database.execute(
            "CREATE TRIGGER fail_save BEFORE INSERT ON attention_items "
            "BEGIN SELECT RAISE(ABORT, 'injected failure'); END"
        )

    with pytest.raises(AttentionInboxError, match="^storage_unavailable$"):
        component.publish(
            {"group_key": "new", "group_label": "New", "kind": "action", "description": "Fail"}
        )

    reconstructed = create_sqlite_attention_inbox_component(path)

    assert reconstructed.get_entry(accepted.item_id) == component.get_entry(accepted.item_id)
    assert len(reconstructed.snapshot().items) == 1
    assert [group.group_key for group in reconstructed.snapshot().groups] == ["old"]


def test_startup_storage_failure_and_no_memory_fallback(tmp_path: Path) -> None:
    with pytest.raises(AttentionInboxError, match="^storage_unavailable$"):
        create_sqlite_attention_inbox_component(tmp_path / "missing" / "attention.sqlite")

    with pytest.raises(AttentionInboxError, match="^invalid_configuration$"):
        create_sqlite_attention_inbox_component(Path(":memory:"))


def test_accepted_sqlite_data_gains_default_importance_without_losing_fields(
    tmp_path: Path,
) -> None:
    path = tmp_path / "attention.sqlite"

    # This accepted storage format predates persisted group importance.
    with sqlite3.connect(path) as database:
        database.executescript(
            "CREATE TABLE attention_groups (group_key TEXT PRIMARY KEY, group_label TEXT NOT NULL);"
            "CREATE TABLE attention_items (item_id TEXT PRIMARY KEY, group_key TEXT NOT NULL "
            "REFERENCES attention_groups(group_key), kind TEXT NOT NULL, "
            "description TEXT NOT NULL, "
            "source_label TEXT, context_path TEXT, received_at TEXT NOT NULL, "
            "seen INTEGER NOT NULL DEFAULT 0, actioned INTEGER NOT NULL DEFAULT 0);"
        )

        database.execute("INSERT INTO attention_groups VALUES ('key', 'First')")
        database.execute(
            "INSERT INTO attention_items VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "accepted-id",
                "key",
                "review",
                "  café\n",
                "",
                "../inert",
                "2026-11-01T01:02:03.000004Z",
                1,
                1,
            ),
        )

    component = create_sqlite_attention_inbox_component(path)
    before = component.snapshot()

    assert before.groups[0].importance == "medium"
    assert before.items[0].item_id == "accepted-id"
    assert before.items[0].seen and before.items[0].actioned
    assert before.items[0].description == "  café\n"
    assert before.items[0].source_label == ""
    assert before.items[0].context_path == "../inert"
    assert before.items[0].received_at == "2026-11-01T01:02:03.000004Z"
    assert component.set_importance("key", "high").group_label == "First"
    component.publish(
        {"group_key": "key", "group_label": "Later", "kind": "notice", "description": "New"}
    )

    reconstructed = create_sqlite_attention_inbox_component(path)

    assert reconstructed.get_entry("accepted-id") == before.items[0]
    assert reconstructed.snapshot().groups[0].importance == "high"
    assert reconstructed.snapshot().groups[0].group_label == "First"


def test_triage_commit_failure_returns_no_changed_state(tmp_path: Path) -> None:
    path = tmp_path / "attention.sqlite"
    component = create_sqlite_attention_inbox_component(path)
    receipt = component.publish(
        {"group_key": "key", "group_label": "First", "kind": "notice", "description": "Saved"}
    )

    before = component.snapshot()

    # A failure after UPDATE executes proves rollback at the real storage seam.
    with sqlite3.connect(path) as database:
        for table in ["attention_items", "attention_groups"]:
            database.execute(
                f"CREATE TRIGGER fail_{table} AFTER UPDATE ON {table} "
                "BEGIN SELECT RAISE(ABORT, 'injected private failure'); END"
            )

    for operation in [
        lambda: component.set_seen(receipt.item_id, True),
        lambda: component.set_actioned(receipt.item_id, True),
        lambda: component.set_importance("key", "high"),
    ]:
        with pytest.raises(AttentionInboxError, match="^storage_unavailable$"):
            operation()

        assert component.snapshot() == before
