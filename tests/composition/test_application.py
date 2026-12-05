import json
import sqlite3
import subprocess
import sys
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import cast

import pytest
from starlette.testclient import TestClient
from starlette.types import Message, Scope

from honeyforge.composition import create_application
from honeyforge.configuration import ConfigurationError


def environment(tmp_path: Path) -> dict[str, str]:
    return {
        "ATTENTION_DB_PATH": str(tmp_path / "attention.sqlite"),
        "ATTENTION_PUBLISH_TOKEN": "publish-secret",
        "ATTENTION_TRIAGE_TOKEN": "read-secret",
        "ATTENTION_ALLOWED_HOSTS": "testserver",
    }


def rpc(
    client: TestClient, method: str, params: dict[str, object], token: str = "publish-secret"
) -> dict[str, object]:
    response = client.post(
        "/mcp",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": "2025-11-25",
        },
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
    )

    assert response.status_code == 200, response.text
    return cast(dict[str, object], response.json())


def test_registered_tool_receipt_http_reads_and_reconstruction(tmp_path: Path) -> None:
    settings = environment(tmp_path)

    with TestClient(create_application(settings)) as client:
        tools = rpc(client, "tools/list", {})

        assert [t["name"] for t in tools["result"]["tools"]] == ["publish_attention_item"]  # type: ignore[index]
        called = rpc(
            client,
            "tools/call",
            {
                "name": "publish_attention_item",
                "arguments": {
                    "group_key": "key",
                    "group_label": "First",
                    "kind": "review",
                    "description": "Résumé",
                },
            },
        )

        # JSON-RPC returns an untyped nested object at the transport boundary.
        receipt = cast(dict[str, object], called["result"]["structuredContent"])  # type: ignore[index]
        assert set(receipt) == {"item_id", "received_at"}
        read_headers = {"Authorization": "Bearer read-secret"}
        snapshot = client.get("/api/v1/snapshot", headers=read_headers).json()
        item = client.get(f"/api/v1/items/{receipt['item_id']}", headers=read_headers).json()

        assert snapshot == {
            "items": [
                {
                    "item_id": receipt["item_id"],
                    "group_key": "key",
                    "kind": "review",
                    "description": "Résumé",
                    "source_label": None,
                    "context_path": None,
                    "received_at": receipt["received_at"],
                    "seen": False,
                    "actioned": False,
                }
            ],
            "groups": [{"group_key": "key", "group_label": "First", "importance": "medium"}],
        }
        assert item == snapshot["items"][0]
        assert client.get("/api/v1/items/missing", headers=read_headers).json() == {
            "error": "not_found"
        }

    with TestClient(create_application(settings)) as client:
        assert client.get("/api/v1/snapshot", headers=read_headers).json() == snapshot


@pytest.mark.parametrize(
    ("route", "expected_status"),
    [("/api/v1/snapshot", 200), ("/api/v1/items/missing", 404)],
)
def test_http_head_retains_inspection_status_without_body(
    tmp_path: Path, route: str, expected_status: int
) -> None:
    with TestClient(create_application(environment(tmp_path))) as client:
        response = client.head(route, headers={"Authorization": "Bearer read-secret"})

    assert response.status_code == expected_status
    assert response.content == b""


def test_explicit_tool_schema_and_unknown_tool_error(tmp_path: Path) -> None:
    with TestClient(create_application(environment(tmp_path))) as client:
        result = rpc(client, "tools/list", {})
        body = cast(dict[str, object], result["result"])
        tools = cast(list[dict[str, object]], body["tools"])

        assert len(tools) == 1
        assert tools[0]["inputSchema"] == {
            "type": "object",
            "properties": {
                "group_key": {"type": "string"},
                "group_label": {"type": "string"},
                "kind": {
                    "type": "string",
                    "enum": ["question", "approval", "review", "action", "notice"],
                },
                "description": {"type": "string"},
                "source_label": {"type": ["string", "null"], "default": None},
                "context_path": {"type": ["string", "null"], "default": None},
            },
            "required": ["group_key", "group_label", "kind", "description"],
            "additionalProperties": False,
        }

        unknown = rpc(client, "tools/call", {"name": "sensitive-unknown", "arguments": {}})

        assert unknown["result"]["isError"] is True  # type: ignore[index]
        assert unknown["result"]["structuredContent"] == {"error": "unknown_tool"}  # type: ignore[index]
        assert "sensitive" not in json.dumps(unknown)


@pytest.mark.parametrize("route", ["/mcp", "/api/v1/snapshot", "/api/v1/items/missing"])
@pytest.mark.parametrize("token", [None, "wrong", "cross-role"])
def test_missing_wrong_and_cross_role_grants_reject_without_disclosure(
    tmp_path: Path, route: str, token: str | None
) -> None:
    if token == "cross-role":
        token = "read-secret" if route == "/mcp" else "publish-secret"

    headers = {"Authorization": f"Bearer {token}"} if token else {}

    with TestClient(create_application(environment(tmp_path))) as client:
        result = client.get(route, headers=headers)

        assert result.status_code == 401
        assert result.json() == {"error": "unauthorized"}
        assert client.get(
            "/api/v1/snapshot", headers={"Authorization": "Bearer read-secret"}
        ).json() == {"items": [], "groups": []}


@pytest.mark.parametrize(
    "header", [{"Host": "evil.example"}, {"Origin": "http://testserver"}, {"Origin": "null"}]
)
def test_host_and_supplied_origin_reject_both_roles(tmp_path: Path, header: dict[str, str]) -> None:
    with TestClient(create_application(environment(tmp_path))) as client:
        for route, token in [("/mcp", "publish-secret"), ("/api/v1/snapshot", "read-secret")]:
            response = client.get(route, headers=header | {"Authorization": f"Bearer {token}"})

            assert response.status_code == 403
            assert response.json() == {"error": "forbidden"}


@pytest.mark.parametrize(
    "values",
    [
        {},
        {"ATTENTION_PUBLISH_TOKEN": ""},
        {"ATTENTION_TRIAGE_TOKEN": ""},
        {"ATTENTION_TRIAGE_TOKEN": "publish-secret"},
        {"ATTENTION_PUBLISH_TOKEN": " "},
        {"ATTENTION_DB_PATH": ":memory:"},
    ],
)
def test_invalid_configuration_fails_closed(tmp_path: Path, values: dict[str, str]) -> None:
    settings = environment(tmp_path) | values

    if not values:
        del settings["ATTENTION_PUBLISH_TOKEN"]

    with pytest.raises(ConfigurationError, match="^invalid_configuration$"):
        create_application(settings)


@pytest.mark.parametrize(
    "overrides",
    [
        {"KNOWLEDGE_BASE_SPACE_URL": ""},
        {"KNOWLEDGE_BASE_SPACE_URL": "https://secret@private.test/notes"},
        {"KNOWLEDGE_BASE_READER_TOKEN": ""},
        {"KNOWLEDGE_BASE_CONTROL_TOKEN": ""},
        {"KNOWLEDGE_BASE_CONTROL_TOKEN": "publish-secret"},
        {"KNOWLEDGE_BASE_CONTROL_TOKEN": "read-secret"},
        {"KNOWLEDGE_BASE_CONTROL_TOKEN": "fixture-reader"},
    ],
)
def test_knowledge_base_requires_complete_distinct_read_access(
    tmp_path: Path, overrides: dict[str, str]
) -> None:
    settings = environment(tmp_path) | {
        "KNOWLEDGE_BASE_SPACE_URL": "https://private.test/notes",
        "KNOWLEDGE_BASE_READER_TOKEN": "fixture-reader",
        "KNOWLEDGE_BASE_CONTROL_TOKEN": "fixture-control",
    }

    with pytest.raises(ConfigurationError, match="^invalid_configuration$"):
        create_application(settings | overrides)


@pytest.mark.parametrize(
    "overrides",
    [
        {"KNOWLEDGE_BASE_WRITER_TOKEN": "fixture-writer"},
        {"KNOWLEDGE_BASE_WRITE_CONTROL_TOKEN": "fixture-writer-control"},
        {
            "KNOWLEDGE_BASE_WRITER_TOKEN": "fixture-reader",
            "KNOWLEDGE_BASE_WRITE_CONTROL_TOKEN": "fixture-writer-control",
        },
        {
            "KNOWLEDGE_BASE_WRITER_TOKEN": "fixture-writer",
            "KNOWLEDGE_BASE_WRITE_CONTROL_TOKEN": "fixture-control",
        },
        {
            "KNOWLEDGE_BASE_WRITER_TOKEN": "fixture-writer",
            "KNOWLEDGE_BASE_WRITE_CONTROL_TOKEN": "publish-secret",
        },
        {
            "KNOWLEDGE_BASE_WRITER_TOKEN": "fixture-writer",
            "KNOWLEDGE_BASE_WRITE_CONTROL_TOKEN": "read-secret",
        },
        {"KNOWLEDGE_BASE_WRITER_TOKEN": "same", "KNOWLEDGE_BASE_WRITE_CONTROL_TOKEN": "same"},
        {
            "KNOWLEDGE_BASE_WRITER_TOKEN": "valid",
            "KNOWLEDGE_BASE_WRITE_CONTROL_TOKEN": "invalid grant",
        },
        {
            "KNOWLEDGE_BASE_WRITER_TOKEN": "fixture-writer",
            "KNOWLEDGE_BASE_WRITE_CONTROL_TOKEN": "fixture-writer-control",
            "KNOWLEDGE_BASE_SPACE_URL": "",
        },
    ],
)
def test_knowledge_base_write_requires_two_distinct_optional_grants(
    tmp_path: Path, overrides: dict[str, str]
) -> None:
    settings = environment(tmp_path) | {
        "KNOWLEDGE_BASE_SPACE_URL": "https://private.test/notes",
        "KNOWLEDGE_BASE_READER_TOKEN": "fixture-reader",
        "KNOWLEDGE_BASE_CONTROL_TOKEN": "fixture-control",
    }

    with pytest.raises(ConfigurationError, match="^invalid_configuration$"):
        create_application(settings | overrides)


def test_acknowledged_write_with_different_readback_is_uncertain_and_never_retried(
    tmp_path: Path,
) -> None:
    writes: list[tuple[str | None, bytes]] = []
    confirmed = b"# A synthetic note\n"
    competing = b"# A later synthetic edit\n"

    class Provider(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path != "/notes/.fs/field.md" or not writes:
                self.send_error(404)
                return

            self.send_response(200)
            self.send_header("Content-Type", "text/markdown")
            self.end_headers()
            self.wfile.write(competing)

        def do_PUT(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            writes.append((self.headers.get("If-None-Match"), body))

            self.send_response(200)
            self.send_header("ETag", f'"sha256:{sha256(body).hexdigest()}"')
            self.end_headers()

    def call(client: TestClient, tool: str, arguments: dict[str, object]) -> dict[str, object]:
        response = rpc(
            client, "tools/call", {"name": tool, "arguments": arguments}, "write-control"
        )

        return cast(dict[str, object], response["result"])

    with ThreadingHTTPServer(("127.0.0.1", 0), Provider) as provider:
        thread = Thread(target=provider.serve_forever)
        thread.start()

        try:
            settings = environment(tmp_path) | {
                "KNOWLEDGE_BASE_SPACE_URL": f"http://127.0.0.1:{provider.server_port}/notes",
                "KNOWLEDGE_BASE_READER_TOKEN": "fixture-reader",
                "KNOWLEDGE_BASE_CONTROL_TOKEN": "fixture-control",
                "KNOWLEDGE_BASE_WRITER_TOKEN": "fixture-writer",
                "KNOWLEDGE_BASE_WRITE_CONTROL_TOKEN": "write-control",
            }

            with TestClient(create_application(settings)) as client:
                preview = call(
                    client,
                    "preview_knowledge_base_note_change",
                    {
                        "reference": "field",
                        "change": {"operation": "create", "markdown": confirmed.decode()},
                    },
                )

                assert not writes
                delta = cast(dict[str, object], preview["structuredContent"])
                apply = "apply_knowledge_base_note_change"
                arguments = {"reference": "field", "preview_id": delta["preview_id"]}

                for expected in ("uncertain", "refused"):
                    rejected = call(client, apply, arguments)
                    assert rejected["isError"] is True
                    assert rejected["content"] == [{"type": "text", "text": expected}]

                assert writes == [("*", confirmed)]
        finally:
            provider.shutdown()
            thread.join()


def test_validation_storage_and_transport_failures_are_safe(tmp_path: Path) -> None:
    settings = environment(tmp_path)

    with TestClient(create_application(settings)) as client:
        invalid = rpc(
            client,
            "tools/call",
            {
                "name": "publish_attention_item",
                "arguments": {"description": "sensitive-invalid-value"},
            },
        )

        assert invalid["result"]["isError"] is True  # type: ignore[index]
        assert invalid["result"]["structuredContent"] == {"error": "invalid_input"}  # type: ignore[index]
        assert "sensitive-invalid-value" not in json.dumps(invalid)

        with sqlite3.connect(settings["ATTENTION_DB_PATH"]) as database:
            database.execute(
                "CREATE TRIGGER fail_save BEFORE INSERT ON attention_items "
                "BEGIN SELECT RAISE(ABORT, 'sensitive-db-fault'); END"
            )

        failed = rpc(
            client,
            "tools/call",
            {
                "name": "publish_attention_item",
                "arguments": {
                    "group_key": "new",
                    "group_label": "New",
                    "kind": "action",
                    "description": "sensitive-description",
                },
            },
        )

        assert failed["result"]["structuredContent"] == {"error": "storage_unavailable"}  # type: ignore[index]
        assert "sensitive" not in json.dumps(failed)
        headers = {
            "Authorization": "Bearer publish-secret",
            "Accept": "application/json, text/event-stream",
        }
        assert (
            client.post("/mcp", headers=headers, content=b"x" * (128 * 1024 + 1)).status_code == 413
        )

        malformed = client.post(
            "/mcp",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": ["sensitive"]},
            },
        )

        assert malformed.status_code == 400
        assert malformed.json() == {"error": "invalid_request"}
        assert client.get(
            "/api/v1/snapshot", headers={"Authorization": "Bearer read-secret"}
        ).json() == {"items": [], "groups": []}


async def test_streamed_body_limit_does_not_trust_content_length(tmp_path: Path) -> None:
    application = create_application(environment(tmp_path))
    scope: Scope = {
        "type": "http",
        "method": "POST",
        "path": "/mcp",
        "headers": [
            (b"host", b"testserver"),
            (b"authorization", b"Bearer publish-secret"),
            (b"content-length", b"1"),
        ],
    }

    messages: list[Message] = []

    async def receive() -> Message:
        return {"type": "http.request", "body": b"x" * 50000, "more_body": True}

    async def send(message: Message) -> None:
        messages.append(message)

    await application(scope, receive, send)

    assert messages[0]["status"] == 413
    assert json.loads(messages[1]["body"]) == {"error": "body_too_large"}


def test_read_storage_failure_and_snapshot_method_rejection(tmp_path: Path) -> None:
    settings = environment(tmp_path)

    with TestClient(create_application(settings)) as client:
        headers = {"Authorization": "Bearer read-secret"}

        assert client.post("/api/v1/snapshot", headers=headers).status_code == 405

        with sqlite3.connect(settings["ATTENTION_DB_PATH"]) as database:
            database.execute("DROP TABLE attention_items")

        for path in ["/api/v1/snapshot", "/api/v1/items/missing"]:
            response = client.get(path, headers=headers)

            assert response.status_code == 503
            assert response.json() == {"error": "storage_unavailable"}


def test_entrypoint_fails_closed_without_disclosing_configuration() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "honeyforge.main"],
        env={"ATTENTION_PUBLISH_TOKEN": "sensitive-startup-secret"},
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert result.returncode == 1
    assert json.loads(result.stderr) == {"error": "startup_failed"}
    assert result.stdout == ""
