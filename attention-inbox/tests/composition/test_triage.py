from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from attention_inbox.apps.server.composition import create_application

from .test_application import environment, rpc

READER = {"Authorization": "Bearer read-secret"}


def test_http_triage_is_committed_explicit_and_reconstructable(tmp_path: Path) -> None:
    settings = environment(tmp_path)

    with TestClient(create_application(settings)) as client:
        rpc(
            client,
            "tools/call",
            {
                "name": "publish_attention_item",
                "arguments": {
                    "group_key": "key/雪",
                    "group_label": "First",
                    "kind": "action",
                    "description": "  café\n",
                    "source_label": "",
                    "context_path": "../inert",
                },
            },
        )

        before = client.get("/api/v1/snapshot", headers=READER).json()
        original = before["items"][0]
        item_path = "/api/v1/items/" + original["item_id"]

        for _ in range(2):
            result = client.put(item_path + "/seen", headers=READER, json={"seen": True})

            assert result.status_code == 200
            assert result.json() == original | {"seen": True}

        for value in [True, True, False, False, True]:
            result = client.put(item_path + "/actioned", headers=READER, json={"actioned": value})

            assert result.status_code == 200
            assert result.json() == original | {"seen": True, "actioned": value}

        for importance in ["high", "low", "medium", "high"]:
            result = client.put(
                "/api/v1/groups/importance",
                headers=READER,
                json={"group_key": "key/雪", "importance": importance},
            )

            assert result.status_code == 200
            assert result.json() == before["groups"][0] | {"importance": importance}

        final = client.get("/api/v1/snapshot", headers=READER).json()

        assert final == {
            "items": [original | {"seen": True, "actioned": True}],
            "groups": [before["groups"][0] | {"importance": "high"}],
        }
        assert client.get(item_path, headers=READER).json() == final["items"][0]

    with TestClient(create_application(settings)) as client:
        assert client.get("/api/v1/snapshot", headers=READER).json() == final


@pytest.mark.parametrize(
    ("suffix", "body"),
    [
        ("items/missing/seen", b'{"seen":false}'),
        ("items/missing/seen", b'{"seen":1}'),
        ("items/missing/seen", b'{"seen":"true"}'),
        ("items/missing/seen", b'{"seen":true,"seen":false}'),
        ("items/missing/seen", b'{"seen":true,"extra":0}'),
        ("items/missing/seen", b"[]"),
        ("items/missing/seen", b"null"),
        ("items/missing/seen", b"{"),
        ("items/missing/seen", b"\xff"),
        ("items/missing/seen", b"{}"),
        ("items/missing/seen", b"[" * 1100 + b"0" + b"]" * 1100),
        ("items/missing/actioned", b'{"actioned":null}'),
        ("items/missing/actioned", b'{"actioned":0}'),
        ("items/missing/actioned", b'{"actioned":NaN}'),
        ("groups/importance", b'{"group_key":"key","importance":"urgent"}'),
        ("groups/importance", b'{"group_key":1,"importance":"high"}'),
        ("groups/importance", b'{"group_key":"key","importance":[]}'),
        ("groups/importance", b'{"group_key":"\\ud800","importance":"high"}'),
    ],
)
def test_invalid_updates_are_safe(tmp_path: Path, suffix: str, body: bytes) -> None:
    with TestClient(create_application(environment(tmp_path))) as client:
        response = client.put("/api/v1/" + suffix, content=body, headers=READER)

        assert response.status_code == 400
        assert response.json() == {"error": "invalid_input"}
        assert client.get("/api/v1/snapshot", headers=READER).json() == {"items": [], "groups": []}


@pytest.mark.parametrize(
    ("path", "values"),
    [
        ("/api/v1/items/missing/seen", {"seen": True}),
        ("/api/v1/items/missing/actioned", {"actioned": False}),
        ("/api/v1/groups/importance", {"group_key": "missing", "importance": "high"}),
    ],
)
def test_update_access_not_found_and_bounds(
    tmp_path: Path, path: str, values: dict[str, object]
) -> None:
    with TestClient(create_application(environment(tmp_path))) as client:
        for token in [None, "wrong", "publish-secret"]:
            headers = {} if token is None else {"Authorization": "Bearer " + token}
            response = client.put(path, headers=headers, json=values)

            assert response.status_code == 401
            assert response.json() == {"error": "unauthorized"}

        for headers in [{"Host": "evil.example"}, {"Origin": "http://testserver"}]:
            response = client.put(path, headers=READER | headers, json=values)

            assert response.status_code == 403
            assert response.json() == {"error": "forbidden"}

        response = client.put(path, headers=READER, json=values)

        assert response.status_code == 404
        assert response.json() == {"error": "not_found"}
        assert client.put(path, headers=READER, content=b"x" * 131073).status_code == 413
        assert client.get("/api/v1/snapshot", headers=READER).json() == {"items": [], "groups": []}


def test_storage_failure_rolls_back_updates_without_disclosure(tmp_path: Path) -> None:
    settings = environment(tmp_path)

    with TestClient(create_application(settings)) as client:
        rpc(
            client,
            "tools/call",
            {
                "name": "publish_attention_item",
                "arguments": {
                    "group_key": "key",
                    "group_label": "First",
                    "kind": "notice",
                    "description": "Synthetic sensitive text",
                },
            },
        )

        before = client.get("/api/v1/snapshot", headers=READER).json()
        path = "/api/v1/items/" + before["items"][0]["item_id"]
        database = tmp_path / "attention.sqlite"
        retained = tmp_path / "retained.sqlite"

        # Move the retained file out of reach and substitute an unavailable storage location.
        database.rename(retained)
        database.mkdir()

        for route, values in [
            (path + "/seen", {"seen": True}),
            (path + "/actioned", {"actioned": True}),
            ("/api/v1/groups/importance", {"group_key": "key", "importance": "high"}),
        ]:
            response = client.put(route, headers=READER, json=values)

            assert response.status_code == 503
            assert response.json() == {"error": "storage_unavailable"}

        database.rmdir()
        retained.rename(database)

        assert client.get("/api/v1/snapshot", headers=READER).json() == before


def test_composed_overlapping_publication_and_triage_preserves_all_updates(tmp_path: Path) -> None:
    with TestClient(create_application(environment(tmp_path))) as client:
        arguments = {
            "group_key": "overlap",
            "group_label": "First",
            "kind": "notice",
            "description": "Synthetic overlap",
        }

        def publish() -> str:
            response = rpc(
                client, "tools/call", {"name": "publish_attention_item", "arguments": arguments}
            )

            # The existing JSON-RPC test helper deliberately retains the transport boundary.
            return str(response["result"]["structuredContent"]["item_id"])  # type: ignore[index]

        first = publish()
        original = client.get("/api/v1/items/" + first, headers=READER).json()

        def exercise(index: int) -> str:
            identity = publish()

            for route, values in [
                (f"/api/v1/items/{first}/seen", {"seen": True}),
                (f"/api/v1/items/{first}/actioned", {"actioned": True}),
                ("/api/v1/groups/importance", {"group_key": "overlap", "importance": "high"}),
            ]:
                assert client.put(route, headers=READER, json=values).status_code == 200

            return identity

        with ThreadPoolExecutor(max_workers=8) as pool:
            identities = set(pool.map(exercise, range(24))) | {first}

        snapshot = client.get("/api/v1/snapshot", headers=READER).json()

        assert len(identities) == 25
        assert {item["item_id"] for item in snapshot["items"]} == identities
        assert client.get("/api/v1/items/" + first, headers=READER).json() == original | {
            "seen": True,
            "actioned": True,
        }
        assert all(
            not item["seen"] and not item["actioned"]
            for item in snapshot["items"]
            if item["item_id"] != first
        )
        assert snapshot["groups"] == [
            {"group_key": "overlap", "group_label": "First", "importance": "high"}
        ]
