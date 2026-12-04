"""Exercise both grants from inside a disposable fixture project."""

import json
import time
from collections import Counter
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException, HTTPResponse
from typing import cast

GATEWAY = "gateway:8080"
MCP = "/mcp"
CHAT = "/v1/chat/completions"
MCP_GRANT = "fixture-mcp-only"
CHAT_GRANT = "fixture-chat-only"
TARGETS = {
    "mcp": "mcp-upstream:8090",
    "model": "model-upstream:8090",
    "excluded": "excluded-upstream:8090",
}

MCP_VERSION = "2025-06-18"
INITIALIZE = {
    "protocolVersion": MCP_VERSION,
    "capabilities": {},
    "clientInfo": {"name": "fixture-probe", "version": "1"},
}

CHAT_REQUEST = {
    "model": "fixture-model",
    "messages": [{"role": "user", "content": "Return the synthetic model identity."}],
}


@dataclass(frozen=True)
class Reply:
    status: int
    payload: object
    session: str | None


def sse_payload(response: HTTPResponse) -> object:
    data: list[bytes] = []

    for line in response:
        if line.strip() == b"" and data:
            return json.loads(b"\n".join(data))

        if line.startswith(b"data:"):
            data.append(line[5:].strip())

    raise AssertionError("MCP stream closed before a JSON-RPC message")


def send(
    origin: str,
    method: str,
    path: str,
    *,
    body: object = None,
    grant: str | None = None,
    session: str | None = None,
) -> Reply:
    headers = {"Accept": "application/json, text/event-stream"}

    if body is not None:
        headers["Content-Type"] = "application/json"

    if grant is not None:
        headers["Authorization"] = f"Bearer {grant}"

    if path == MCP:
        headers["MCP-Protocol-Version"] = MCP_VERSION

    if session is not None:
        headers["Mcp-Session-Id"] = session

    connection = HTTPConnection(origin, timeout=4)

    try:
        connection.request(method, path, None if body is None else json.dumps(body), headers)

        with connection.getresponse() as response:
            content_type = response.getheader("Content-Type", "").split(";", 1)[0]
            payload: object = None

            if response.status == 200:
                if content_type == "text/event-stream":
                    payload = sse_payload(response)
                elif content_type == "application/json":
                    payload = json.loads(response.read())

            return Reply(response.status, payload, response.getheader("Mcp-Session-Id"))
    finally:
        connection.close()


def rpc(
    method: str,
    grant: str | None,
    *,
    request_id: int | None = None,
    params: object = None,
    session: str | None = None,
) -> Reply:
    body: dict[str, object] = {"jsonrpc": "2.0", "method": method}

    if request_id is not None:
        body["id"] = request_id

    if params is not None:
        body["params"] = params

    return send(GATEWAY, "POST", MCP, body=body, grant=grant, session=session)


def rpc_result(reply: Reply, request_id: int) -> object:
    require_status(reply, 200)

    match object_fields(reply.payload):
        case {"jsonrpc": "2.0", "id": matched_id, "result": result} if matched_id == request_id:
            return result
        case _:
            raise AssertionError(f"Expected JSON-RPC result {request_id}, got {reply.payload!r}")


def object_fields(payload: object) -> dict[str, object]:
    if not isinstance(payload, dict):
        raise AssertionError(f"Expected a JSON object, got {payload!r}")

    # JSON object keys are necessarily strings; field values are checked by each consumer.
    return cast("dict[str, object]", payload)


def require_status(reply: Reply, expected: int) -> None:
    if reply.status != expected:
        raise AssertionError(f"Expected HTTP {expected}, got HTTP {reply.status}")


def observe() -> dict[str, Counter[str]]:
    observed: dict[str, Counter[str]] = {}

    for target, origin in TARGETS.items():
        reply = send(origin, "GET", "/_arrivals")
        require_status(reply, 200)

        fields = object_fields(reply.payload)

        if fields.get("target") != target:
            raise AssertionError(f"Observation endpoint does not identify {target}")

        counts = object_fields(fields.get("counts"))

        counters: Counter[str] = Counter()

        for key, value in counts.items():
            if type(value) is not int or value < 0:
                raise AssertionError(f"Invalid arrival count for {target}: {key!r}={value!r}")

            counters[key] = value

        observed[target] = counters

    return observed


@contextmanager
def arrivals(
    case: str,
    *,
    target: str | None = None,
    expected: tuple[str, ...] = (),
    exact: bool = True,
) -> Generator[None]:
    before = observe()

    try:
        yield
    finally:
        after = observe()
        delta = {name: counts - before[name] for name, counts in after.items()}
        print(json.dumps({"case": case, "before": before, "after": after}), flush=True)

        if any(before[name] - counts for name, counts in after.items()):
            raise AssertionError(f"{case}: an arrival counter reset")

        for name, counts in delta.items():
            wanted = Counter(expected) if name == target else Counter[str]()
            matches = counts == wanted if exact or name != target else counts >= wanted

            if not matches:
                raise AssertionError(f"{case}: {name} arrival delta {counts!r}, wanted {wanted!r}")


def wait_for_service(check: Callable[[], object]) -> None:
    deadline = time.monotonic() + 30

    while True:
        try:
            check()
            return
        except (OSError, HTTPException):
            if time.monotonic() >= deadline:
                raise

            time.sleep(0.25)


def prove_mcp() -> tuple[str, str]:
    with arrivals("MCP initialize", target="mcp", expected=("MCP initialize",), exact=False):
        initial = rpc("initialize", MCP_GRANT, request_id=1, params=INITIALIZE)
        result = object_fields(rpc_result(initial, 1))

        if not initial.session or result.get("protocolVersion") != MCP_VERSION:
            raise AssertionError(f"MCP initialize did not negotiate {MCP_VERSION} with a session")

        session = initial.session

    with arrivals("MCP discovery", target="mcp", expected=("MCP tools/list",), exact=False):
        require_status(rpc("notifications/initialized", MCP_GRANT, session=session), 202)
        result = rpc_result(rpc("tools/list", MCP_GRANT, request_id=2, session=session), 2)

        match result:
            case {"tools": [{"name": "fixture_identity"}]}:
                tool = "fixture_identity"
            case _:
                raise AssertionError(f"Expected only fixture_identity, got {result!r}")

    with arrivals("MCP invocation", target="mcp", expected=("MCP tools/call",), exact=False):
        call = rpc(
            "tools/call",
            MCP_GRANT,
            request_id=3,
            params={"name": tool, "arguments": {}},
            session=session,
        )

        result = object_fields(rpc_result(call, 3))

        match result:
            case {"content": [{"type": "text", "text": "fixture-mcp-reply"}]}:
                if result.get("isError") is True:
                    raise AssertionError("MCP reported an error alongside the expected reply")
            case _:
                raise AssertionError(f"Expected fixture-mcp-reply, got {result!r}")

    return session, tool


def prove_chat() -> None:
    with arrivals("chat allowed", target="model", expected=(f"POST {CHAT}",)):
        reply = send(GATEWAY, "POST", CHAT, body=CHAT_REQUEST, grant=CHAT_GRANT)
        require_status(reply, 200)

        match reply.payload:
            case {
                "model": "fixture-model",
                "choices": [{"message": {"content": "fixture-model-reply"}}],
            }:
                pass
            case _:
                raise AssertionError(f"Expected fixture-model-reply, got {reply.payload!r}")


def prove_denials(session: str, tool: str) -> None:
    cases = (("cross-grant", CHAT_GRANT, MCP_GRANT), ("no grant", None, None))

    for label, mcp_grant, chat_grant in cases:
        with arrivals(f"MCP initialize {label}"):
            require_status(rpc("initialize", mcp_grant, request_id=4, params=INITIALIZE), 401)

        with arrivals(f"MCP existing session {label}"):
            reply = rpc(
                "tools/call",
                mcp_grant,
                request_id=5,
                params={"name": tool, "arguments": {}},
                session=session,
            )

            require_status(reply, 401)

        with arrivals(f"chat {label}"):
            reply = send(GATEWAY, "POST", CHAT, body=CHAT_REQUEST, grant=chat_grant)
            require_status(reply, 401)


def prove_exclusion() -> None:
    with arrivals("excluded direct control", target="excluded", expected=("GET /excluded",)):
        reply = send(TARGETS["excluded"], "GET", "/excluded")
        require_status(reply, 200)

        if reply.payload != {"reply": "excluded-direct-reply"}:
            raise AssertionError(f"Unexpected excluded-target reply: {reply.payload!r}")

    for label, grant in (("MCP grant", MCP_GRANT), ("chat grant", CHAT_GRANT), ("no grant", None)):
        with arrivals(f"excluded through gateway with {label}"):
            require_status(send(GATEWAY, "GET", "/excluded", grant=grant), 404)


def main() -> None:
    wait_for_service(observe)
    wait_for_service(lambda: require_status(send(GATEWAY, "GET", "/unmatched"), 404))

    session, tool = prove_mcp()
    prove_chat()
    prove_denials(session, tool)
    prove_exclusion()

    print("Both routes, denied arrivals, and excluded-target control passed.", flush=True)


if __name__ == "__main__":
    main()
