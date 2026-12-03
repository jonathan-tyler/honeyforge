import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import httpx
from fastmcp import FastMCP
from fastmcp.client.client import CallToolResult

from honeyforge.dispatch.composition import create_application

COMMIT = "c7c0bce72f289f9c947ed817ddbc42a96dd42133"
INSTRUCTIONS = "Inspect café sources.\nDo not execute the submitted task.\n"
Failure = Literal["none", "timeout", "malformed", "denied", "server", "redirect"]


def payload(result: CallToolResult) -> dict[str, Any]:
    # FastMCP's wire payload is dynamically typed; check omissions, not SDK defaults.
    assert result.structured_content is not None
    return result.structured_content


@dataclass
class ForgejoSubstitute:
    """Named, counted wire-level substitute, not a live Forgejo compatibility claim."""

    create_failure: Failure = "none"
    dispatch_failure: Failure = "none"
    read_status: int = 200
    source_status: int = 200
    commit_response: str = COMMIT
    input_read_status: int | None = None
    lose_input_ack: bool = False
    requests: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])
    issues: dict[int, dict[str, object]] = field(default_factory=dict[int, dict[str, object]])
    inputs: dict[str, bytes] = field(default_factory=dict[str, bytes])
    creates: int = 0
    dispatches: int = 0

    def _failure(self, failure: Failure, request: httpx.Request) -> httpx.Response | None:
        if failure == "timeout":
            raise httpx.ReadTimeout("substitute-private-token", request=request)

        if failure == "malformed":
            return httpx.Response(
                201 if request.url.path.endswith("issues") else 200,
                content=b'{"private-token":',
            )

        if failure in ("denied", "server", "redirect"):
            codes = {"denied": 403, "server": 503, "redirect": 307}
            return httpx.Response(
                codes[failure],
                json={"message": "substitute-private-token"},
                headers={"Location": "https://secret.invalid/credential"},
            )

        return None

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.requests.append((request.method, path))
        assert request.headers["Authorization"] == "token substitute-private-token"

        if path.startswith("/api/packages/operator/generic/dispatch-input/"):
            if request.method == "PUT":
                assert path not in self.inputs
                self.inputs[path] = request.content
                return httpx.Response(503 if self.lose_input_ack else 201)

            assert request.method == "GET"

            if self.input_read_status is not None:
                return httpx.Response(self.input_read_status)

            if path not in self.inputs:
                return httpx.Response(404)

            return httpx.Response(200, content=self.inputs[path])

        if request.method == "GET" and "/git/commits/" in path:
            return httpx.Response(self.source_status, json={"sha": self.commit_response})

        if request.method == "POST":
            assert request.headers["Content-Type"] == "application/json"

            if path == "/api/v1/repos/operator/dispatch/issues":
                self.creates += 1
                number = len(self.issues) + 1
                payload: dict[str, object] = json.loads(request.content)
                self.issues[number] = {"number": number, "labels": [], **payload}
                response = self._failure(self.create_failure, request)
                return response or httpx.Response(201, json=self.issues[number])

            if path.endswith("/labels"):
                self.dispatches += 1
                number = int(path.split("/")[-2])
                assert json.loads(request.content) == {"labels": [7]}
                self.issues[number]["labels"] = [{"id": 7, "name": "dispatch"}]
                response = self._failure(self.dispatch_failure, request)
                return response or httpx.Response(200, json=self.issues[number]["labels"])

        if request.method == "GET" and "/issues/" in path:
            number = int(path.rsplit("/", 1)[1])
            return httpx.Response(self.read_status, json=self.issues.get(number, {}))

        raise AssertionError(f"Unexpected substitute request: {request.method} {path}")


def write_settings(directory: Path, *, source_count: int = 1) -> Path:
    config = directory / "settings.json"
    config.write_text(
        json.dumps(
            {
                "base_url": "https://forgejo.invalid",
                "token": "substitute-private-token",
                "database": str(directory / "assignments.sqlite3"),
                "dispatch_repository": "operator/dispatch",
                "dispatch_label": 7,
                "worker_description": "Fixed trusted worker; dispatch request only",
                "sources": [
                    {
                        "source_id": f"source-{index:03d}",
                        "description": f"Personal source copy {index}",
                        "repository": f"personal/source-{index}",
                    }
                    for index in range(source_count)
                ],
            }
        )
    )

    return config


def application(config: Path, substitute: ForgejoSubstitute) -> tuple[FastMCP, httpx.Client]:
    client = httpx.Client(transport=httpx.MockTransport(substitute.handle))
    return create_application(config, client), client
