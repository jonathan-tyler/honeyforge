"""Real network tests for an explicitly configured disposable service only."""

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


def base_url() -> str:
    return os.environ["ATTENTION_TEST_URL"]


def call_publication(client: httpx.Client, arguments: dict[str, object]) -> httpx.Response:
    return client.post(
        "/mcp",
        headers={
            "Authorization": "Bearer disposable-publisher",
            "Accept": "application/json, text/event-stream",
        },
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "publish_attention_item", "arguments": arguments},
        },
    )


def test_unicode_defaults_retries_order_and_invalid_inputs() -> None:
    publication: dict[str, object] = {
        "group_key": "unicode-雪",
        "group_label": "Shared label",
        "kind": "question",
        "description": "Synthetic café 雪",
    }

    reader = {"Authorization": "Bearer disposable-reader"}

    with httpx.Client(base_url=base_url(), timeout=15) as client:
        first = call_publication(client, publication).json()["result"]["structuredContent"]
        retry = call_publication(client, publication).json()["result"]["structuredContent"]

        assert first["item_id"] != retry["item_id"]

        for kind in ["approval", "review", "action", "notice"]:
            accepted = call_publication(
                client,
                publication
                | {"group_key": kind, "kind": kind, "source_label": "", "context_path": ""},
            )

            assert accepted.json()["result"].get("isError", False) is False

        snapshot = client.get("/api/v1/snapshot", headers=reader).json()
        items = snapshot["items"]
        groups = snapshot["groups"]

        assert items == sorted(items, key=lambda item: (item["received_at"], item["item_id"]))
        assert groups == sorted(groups, key=lambda group: group["group_key"])
        assert all(not item["seen"] and not item["actioned"] for item in items)
        assert all(group["importance"] == "medium" for group in groups)
        assert len([group for group in groups if group["group_label"] == "Shared label"]) == 5

        for item_id in [first["item_id"], retry["item_id"]]:
            item = client.get("/api/v1/items/" + item_id, headers=reader).json()

            assert item["description"] == "Synthetic café 雪"
            assert item["source_label"] is None and item["context_path"] is None

        assert all(
            item["source_label"] == "" and item["context_path"] == ""
            for item in items
            if item["group_key"] in {"approval", "review", "action", "notice"}
        )

        for invalid in [
            {"group_key": " "},
            {"group_label": ""},
            {"description": "\t"},
            {"group_key": "é" * 129},
            {"group_label": "é" * 513},
            {"description": "é" * 24577},
            {"source_label": "é" * 513},
            {"context_path": "é" * 2049},
            {"kind": "unknown"},
            {"kind": 1},
            {"source_label": False},
            {"description": None},
            {"unexpected": "value"},
            # Each field fits, but JSON control-character escaping exceeds the total limit.
            {"description": "\0" * 11000},
        ]:
            response = call_publication(client, publication | invalid)
            result = response.json()["result"]

            assert result["isError"] is True
            assert result["structuredContent"] == {"error": "invalid_input"}

        oversized = client.post(
            "/mcp",
            headers={"Authorization": "Bearer disposable-publisher"},
            content=b" " * 131073,
        )

        assert oversized.status_code == 413
        assert oversized.json() == {"error": "body_too_large"}
        assert client.get("/api/v1/snapshot", headers=reader).json() == snapshot


@pytest.mark.skipif(
    os.environ.get("ATTENTION_TEST_STORAGE_FAILURE") != "1", reason="Fault injection not selected"
)
def test_storage_failure_has_no_receipt_or_partial_group() -> None:
    with httpx.Client(base_url=base_url(), timeout=15) as client:
        reader = {"Authorization": "Bearer disposable-reader"}
        before = client.get("/api/v1/snapshot", headers=reader).json()
        response = client.post(
            "/mcp",
            headers={
                "Authorization": "Bearer disposable-publisher",
                "Accept": "application/json, text/event-stream",
            },
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "publish_attention_item",
                    "arguments": {
                        "group_key": "failed-save",
                        "group_label": "Failure",
                        "kind": "notice",
                        "description": "Synthetic failed publication",
                    },
                },
            },
        )

        result = response.json()["result"]

        assert result["isError"] is True
        assert result["structuredContent"] == {"error": "storage_unavailable"}

        item = before["items"][0]

        for path, values in [
            ("/api/v1/items/" + item["item_id"] + "/seen", {"seen": True}),
            ("/api/v1/items/" + item["item_id"] + "/actioned", {"actioned": not item["actioned"]}),
            ("/api/v1/groups/importance", {"group_key": item["group_key"], "importance": "low"}),
        ]:
            failed = client.put(path, headers=reader, json=values)

            assert failed.status_code == 503
            assert failed.json() == {"error": "storage_unavailable"}

        assert client.get("/api/v1/snapshot", headers=reader).json() == before


def test_official_mcp_client_publication_and_http_inspection() -> None:
    async def exercise() -> None:
        async with httpx.AsyncClient(
            headers={"Authorization": "Bearer disposable-publisher"}, timeout=10
        ) as http:
            async with streamable_http_client(base_url() + "/mcp", http_client=http) as transport:
                async with ClientSession(transport[0], transport[1]) as session:
                    await session.initialize()
                    tools = await session.list_tools()

                    assert [tool.name for tool in tools.tools] == ["publish_attention_item"]
                    receipt = await session.call_tool(
                        "publish_attention_item",
                        {
                            "group_key": "network",
                            "group_label": "Network",
                            "kind": "notice",
                            "description": "Synthetic network publication",
                            "context_path": "../inert",
                        },
                    )

                    assert not receipt.isError
                    assert receipt.structuredContent is not None
                    received_at = receipt.structuredContent["received_at"]

                    assert datetime.fromisoformat(received_at).utcoffset() == UTC.utcoffset(None)

                    async with httpx.AsyncClient(
                        headers={"Authorization": "Bearer disposable-reader"}
                    ) as reader:
                        item = await reader.get(
                            base_url() + "/api/v1/items/" + receipt.structuredContent["item_id"]
                        )

                        assert item.status_code == 200
                        assert item.json() == {
                            "item_id": receipt.structuredContent["item_id"],
                            "received_at": received_at,
                            "group_key": "network",
                            "kind": "notice",
                            "description": "Synthetic network publication",
                            "source_label": None,
                            "context_path": "../inert",
                            "seen": False,
                            "actioned": False,
                        }

                        snapshot = (await reader.get(base_url() + "/api/v1/snapshot")).json()

                        assert item.json() in snapshot["items"]
                        assert {
                            "group_key": "network",
                            "group_label": "Network",
                            "importance": "medium",
                        } in snapshot["groups"]

                        missing = await reader.get(base_url() + "/api/v1/items/missing")

                        assert missing.status_code == 404
                        assert missing.json() == {"error": "not_found"}
                        assert (
                            await reader.get(base_url() + "/api/v1/snapshot")
                        ).json() == snapshot

    asyncio.run(exercise())


def test_concurrency_grants_validation_and_first_label() -> None:
    def publish(index: int) -> str:
        with httpx.Client(timeout=15) as client:
            response = client.post(
                base_url() + "/mcp",
                headers={
                    "Authorization": "Bearer disposable-publisher",
                    "Accept": "application/json, text/event-stream",
                },
                json={
                    "jsonrpc": "2.0",
                    "id": index,
                    "method": "tools/call",
                    "params": {
                        "name": "publish_attention_item",
                        "arguments": {
                            "group_key": "concurrent",
                            "group_label": "First" if index == 0 else "Later",
                            "kind": "action",
                            "description": f"Synthetic {index}",
                        },
                    },
                },
            )

            assert response.status_code == 200
            return response.json()["result"]["structuredContent"]["item_id"]

    first = publish(0)

    with ThreadPoolExecutor(max_workers=8) as pool:
        identities = set(pool.map(publish, range(1, 25))) | {first}

    assert len(identities) == 25

    with httpx.Client(base_url=base_url(), timeout=10) as client:
        reader = {"Authorization": "Bearer disposable-reader"}
        snapshot = client.get("/api/v1/snapshot", headers=reader).json()

        assert identities <= {item["item_id"] for item in snapshot["items"]}
        assert len([item for item in snapshot["items"] if item["group_key"] == "concurrent"]) == 25
        assert {item["group_key"] for item in snapshot["items"]} == {
            group["group_key"] for group in snapshot["groups"]
        }

        assert (
            next(g for g in snapshot["groups"] if g["group_key"] == "concurrent")["group_label"]
            == "First"
        )

        for path, token in [
            ("/mcp", "disposable-reader"),
            ("/api/v1/snapshot", "disposable-publisher"),
            ("/api/v1/items/" + first, "disposable-publisher"),
        ]:
            for grant in [None, "", "wrong", token]:
                headers = (
                    {}
                    if grant is None
                    else {"Authorization": f"Bearer {grant}" if grant else "Bearer"}
                )

                denied = client.get(path, headers=headers)

                assert denied.status_code == 401
                assert denied.json() == {"error": "unauthorized"}

        for path, grant in [
            ("/api/v1/snapshot", "disposable-reader"),
            ("/mcp", "disposable-publisher"),
        ]:
            for unsafe in [
                {"Host": "evil.example"},
                {"Origin": "http://attention:8080"},
                {"Origin": "null"},
            ]:
                denied = client.get(path, headers={"Authorization": f"Bearer {grant}"} | unsafe)

                assert denied.status_code == 403
                assert denied.json() == {"error": "forbidden"}

        invalid = client.post(
            "/mcp",
            headers={
                "Authorization": "Bearer disposable-publisher",
                "Accept": "application/json, text/event-stream",
            },
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "publish_attention_item",
                    "arguments": {"description": "sensitive-invalid"},
                },
            },
        )

        assert invalid.json()["result"]["structuredContent"] == {"error": "invalid_input"}
        assert "sensitive-invalid" not in invalid.text
        assert client.get("/api/v1/snapshot", headers=reader).json() == snapshot


def test_explicit_triage_preserves_fields_with_overlapping_publication() -> None:
    reader = {"Authorization": "Bearer disposable-reader"}
    publication: dict[str, object] = {
        "group_key": "triage/雪",
        "group_label": "Triage first",
        "kind": "review",
        "description": "Synthetic triage café\n",
        "source_label": "",
        "context_path": "../inert",
    }

    with httpx.Client(base_url=base_url(), timeout=15) as client:
        receipt = call_publication(client, publication).json()["result"]["structuredContent"]
        path = "/api/v1/items/" + receipt["item_id"]
        original = client.get(path, headers=reader).json()

        for _ in range(2):
            response = client.put(path + "/seen", headers=reader, json={"seen": True})

            assert response.status_code == 200
            assert response.json() == original | {"seen": True}

        for value in [True, True, False, False]:
            response = client.put(path + "/actioned", headers=reader, json={"actioned": value})

            assert response.status_code == 200
            assert response.json() == original | {"seen": True, "actioned": value}

        before = client.get("/api/v1/snapshot", headers=reader).json()

        for route, values, expected in [
            (path + "/seen", {"seen": False}, 400),
            (path + "/actioned", {"actioned": 1}, 400),
            ("/api/v1/items/missing/seen", {"seen": True}, 404),
            ("/api/v1/groups/importance", {"group_key": "missing", "importance": "high"}, 404),
            ("/api/v1/groups/importance", {"group_key": "triage/雪", "importance": "urgent"}, 400),
        ]:
            assert client.put(route, headers=reader, json=values).status_code == expected

        for route, values in [
            (path + "/seen", {"seen": True}),
            (path + "/actioned", {"actioned": True}),
            ("/api/v1/groups/importance", {"group_key": "triage/雪", "importance": "high"}),
        ]:
            for token in ["wrong", "disposable-publisher"]:
                denied = client.put(
                    route, headers={"Authorization": "Bearer " + token}, json=values
                )

                assert denied.status_code == 401

            for unsafe in [{"Host": "evil.example"}, {"Origin": "http://attention:8080"}]:
                assert client.put(route, headers=reader | unsafe, json=values).status_code == 403

        assert client.get("/api/v1/snapshot", headers=reader).json() == before

        for importance in ["low", "medium", "high", "high"]:
            response = client.put(
                "/api/v1/groups/importance",
                headers=reader,
                json={"group_key": "triage/雪", "importance": importance},
            )

            assert response.status_code == 200
            assert response.json() == {
                "group_key": "triage/雪",
                "group_label": "Triage first",
                "importance": importance,
            }

    def overlap(index: int) -> str:
        with httpx.Client(base_url=base_url(), timeout=15) as client:
            receipt = call_publication(client, publication | {"group_label": "Later"}).json()[
                "result"
            ]["structuredContent"]

            assert (
                client.put(path + "/seen", headers=reader, json={"seen": True}).status_code == 200
            )
            assert (
                client.put(path + "/actioned", headers=reader, json={"actioned": True}).status_code
                == 200
            )
            return receipt["item_id"]

    with ThreadPoolExecutor(max_workers=8) as pool:
        identities = set(pool.map(overlap, range(24))) | {original["item_id"]}

    with httpx.Client(base_url=base_url(), timeout=15) as client:
        snapshot = client.get("/api/v1/snapshot", headers=reader).json()

        assert len(identities) == 25
        assert identities <= {item["item_id"] for item in snapshot["items"]}
        assert client.get(path, headers=reader).json() == original | {
            "seen": True,
            "actioned": True,
        }
        assert {
            "group_key": "triage/雪",
            "group_label": "Triage first",
            "importance": "high",
        } in snapshot["groups"]
