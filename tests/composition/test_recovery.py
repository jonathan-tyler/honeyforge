import subprocess
import sys
from pathlib import Path

from starlette.testclient import TestClient

from honeyforge.composition import create_application

from .test_application import environment, rpc
from .test_triage import READER

TRANSFER = (
    Path(__file__).resolve().parents[2] / "deployment/attention-inbox/runtime/state_transfer.py"
)


def test_stopped_backup_restore_preserves_public_state_and_refuses_nonempty(tmp_path: Path) -> None:
    original = tmp_path / "original"
    backup = tmp_path / "backup"
    restored = tmp_path / "restored"

    for directory in [original, backup, restored]:
        directory.mkdir()

    settings = environment(original)

    with TestClient(create_application(settings)) as client:
        for key in ["first/雪", "second"]:
            rpc(
                client,
                "tools/call",
                {
                    "name": "publish_attention_item",
                    "arguments": {
                        "group_key": key,
                        "group_label": "Equal labels",
                        "kind": "review",
                        "description": "  café\n",
                        "source_label": "",
                        "context_path": "../inert",
                    },
                },
            )

        items = client.get("/api/v1/snapshot", headers=READER).json()["items"]
        path = "/api/v1/items/" + items[0]["item_id"]

        assert client.put(path + "/seen", headers=READER, json={"seen": True}).status_code == 200
        assert (
            client.put(path + "/actioned", headers=READER, json={"actioned": True}).status_code
            == 200
        )
        assert (
            client.put(
                "/api/v1/groups/importance",
                headers=READER,
                json={"group_key": "first/雪", "importance": "low"},
            ).status_code
            == 200
        )
        before = client.get("/api/v1/snapshot", headers=READER).json()

        assert before["groups"] == [
            {"group_key": "first/雪", "group_label": "Equal labels", "importance": "low"},
            {"group_key": "second", "group_label": "Equal labels", "importance": "medium"},
        ]
        assert before["items"][0]["seen"] and before["items"][0]["actioned"]
        assert not before["items"][1]["seen"] and not before["items"][1]["actioned"]

    source_bytes = Path(settings["ATTENTION_DB_PATH"]).read_bytes()

    for operation, source, target in [
        ("backup", original / "attention.sqlite", backup),
        ("restore", backup / "attention.sqlite", restored),
    ]:
        completed = subprocess.run(
            [
                sys.executable,
                str(TRANSFER),
                operation,
                "--source-db",
                str(source),
                "--destination-dir",
                str(target),
                "--service-stopped",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )

        assert completed.returncode == 0, completed.stdout + completed.stderr

    with TestClient(create_application(environment(restored))) as client:
        assert client.get("/api/v1/snapshot", headers=READER).json() == before

    target_bytes = (restored / "attention.sqlite").read_bytes()
    backup_bytes = (backup / "attention.sqlite").read_bytes()
    refused = subprocess.run(
        [
            sys.executable,
            str(TRANSFER),
            "restore",
            "--source-db",
            str(backup / "attention.sqlite"),
            "--destination-dir",
            str(restored),
            "--service-stopped",
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert refused.returncode == 1
    assert refused.stdout.strip() == '{"error": "destination_not_empty"}'
    assert (restored / "attention.sqlite").read_bytes() == target_bytes
    assert (backup / "attention.sqlite").read_bytes() == backup_bytes
    assert Path(settings["ATTENTION_DB_PATH"]).read_bytes() == source_bytes


def test_restore_refuses_hidden_nonempty_and_invalid_source_without_changes(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite"
    target = tmp_path / "target"

    source.write_bytes(b"not a SQLite database")
    target.mkdir()
    (target / ".keep").write_text("retain", encoding="utf-8")

    command = [
        sys.executable,
        str(TRANSFER),
        "restore",
        "--source-db",
        str(source),
        "--destination-dir",
        str(target),
        "--service-stopped",
    ]

    assert subprocess.run(command, capture_output=True, timeout=10).returncode == 1
    assert (target / ".keep").read_text(encoding="utf-8") == "retain"
    (target / ".keep").unlink()

    assert subprocess.run(command, capture_output=True, timeout=10).returncode == 1
    assert list(target.iterdir()) == []
    assert source.read_bytes() == b"not a SQLite database"
