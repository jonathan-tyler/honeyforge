"""Loopback-only browser and native MCP client for the disposable companion."""

import base64
import hashlib
import json
import secrets
import time
from dataclasses import dataclass
from html.parser import HTMLParser
from http.client import HTTPConnection
from http.cookies import SimpleCookie
from typing import cast
from urllib.parse import parse_qs, urlencode, urlsplit


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def as_object(value: object) -> dict[str, object]:
    require(isinstance(value, dict), "Expected a JSON object")
    return cast(dict[str, object], value)


def as_text(value: object) -> str:
    if not isinstance(value, str):
        raise RuntimeError("Expected a string")

    return value


@dataclass(frozen=True)
class Reply:
    status: int
    headers: dict[str, str]
    body: bytes

    def json(self) -> dict[str, object]:
        return as_object(json.loads(self.body))

    def expect(self, status: int, step: str) -> None:
        require(self.status == status, f"{step}: expected HTTP {status}, got {self.status}")


class ConsentInputs(HTMLParser):
    def __init__(self, body: bytes) -> None:
        super().__init__()
        self.csrf = ""
        self.spaces: set[str] = set()
        self.feed(body.decode())

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "input":
            return

        fields = dict(attrs)
        value = fields.get("value") or ""

        if fields.get("name") == "csrf_token":
            self.csrf = value
        elif fields.get("name") == "space":
            self.spaces.add(value)


class SilverBullet:
    def __init__(self, port: int) -> None:
        self.port = port
        self.origin = f"http://127.0.0.1:{port}"
        self.cookie = SimpleCookie()

    def request(
        self,
        route: str,
        *,
        method: str | None = None,
        data: dict[str, object] | None = None,
        form: dict[str, str] | None = None,
        browser: bool = False,
        token: str | None = None,
        accept: str = "*/*",
    ) -> Reply:
        headers = {"Accept": accept}
        body = None

        if browser:
            headers["Cookie"] = "; ".join(
                f"{name}={cookie.coded_value}" for name, cookie in self.cookie.items()
            )
            headers["Origin"] = self.origin

        if token:
            headers["Authorization"] = f"Bearer {token}"

        if data is not None:
            body = json.dumps(data).encode()
            headers["Content-Type"] = "application/json"
        elif form is not None:
            body = urlencode(form).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"

        connection = HTTPConnection("127.0.0.1", self.port, timeout=5)

        try:
            connection.request(
                method or ("POST" if body is not None else "GET"), route, body, headers
            )
            response = connection.getresponse()

            if browser:
                for name, value in response.getheaders():
                    if name.lower() == "set-cookie":
                        self.cookie.load(value)

            return Reply(
                response.status,
                {key.lower(): value for key, value in response.getheaders()},
                response.read(),
            )
        finally:
            connection.close()

    def ready(self, route: str) -> None:
        deadline = time.monotonic() + 30

        while time.monotonic() < deadline:
            try:
                if self.request(route).status == 200:
                    return
            except OSError:
                pass

            time.sleep(0.25)

        raise RuntimeError(f"SilverBullet did not become ready at {route}")

    def setup(self, username: str, password: str) -> None:
        self.ready("/.setup/api/status")
        result = self.request(
            "/.setup/api/complete",
            data={"adminUsername": username, "adminPassword": password},
        )

        result.expect(200, "Finish first-run account setup")
        require(result.json().get("status") == "ok", "First-run account setup failed")
        self.ready("/.well-known/oauth-protected-resource/.mcp")

    def sign_in(self, username: str, password: str) -> None:
        self.cookie.clear()
        result = self.request(
            "/.dashboard/api/login",
            data={"username": username, "password": password},
            browser=True,
        )

        result.expect(200, "Browser sign-in")
        require(result.json().get("status") == "ok" and bool(self.cookie), "Browser sign-in failed")

    def consent(self, space: str, decoy: str) -> str:
        resource = f"{self.origin}/.mcp"
        discovery = self.request("/.well-known/oauth-protected-resource/.mcp")
        discovery.expect(200, "Discover MCP protected resource")
        require(discovery.json().get("resource") == resource, "Unexpected MCP resource")

        metadata = self.request("/.well-known/oauth-authorization-server")
        metadata.expect(200, "Discover MCP authorization server")
        require(metadata.json().get("issuer") == self.origin, "Unexpected OAuth issuer")

        # Never follow the callback; only inspect its authorization response.
        callback = "http://127.0.0.1/callback"
        client = self.request(
            "/.auth/register",
            data={
                "client_name": "Knowledge Base fixture smoke",
                "redirect_uris": [callback],
                "token_endpoint_auth_method": "none",
            },
        )

        client.expect(201, "Register disposable MCP app")
        client_id = as_text(client.json()["client_id"])
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        nonce = secrets.token_urlsafe(24)
        route = "/.auth/mcp/authorize"
        params = {
            "client_id": client_id,
            "redirect_uri": callback,
            "response_type": "code",
            "resource": resource,
            "scope": "mcp",
            "state": nonce,
            "code_challenge_method": "S256",
            "code_challenge": challenge.decode().rstrip("="),
        }

        consent = self.request(f"{route}?{urlencode(params)}", browser=True)
        consent.expect(200, "Open signed-in MCP consent page")
        inputs = ConsentInputs(consent.body)

        require(bool(inputs.csrf), "Consent page did not contain a CSRF token")
        require({space, decoy} <= inputs.spaces, "Consent did not offer both fixture spaces")
        approval = self.request(
            route,
            form={**params, "csrf_token": inputs.csrf, "decision": "approve", "space": space},
            browser=True,
        )

        approval.expect(302, "Approve only the notes space")
        location = urlsplit(approval.headers["location"])
        require(location._replace(query="").geturl() == callback, "Unexpected OAuth redirect")

        query = parse_qs(location.query)
        require(query.get("state") == [nonce], "OAuth state did not round-trip")

        exchange = self.request(
            "/.auth/mcp/token",
            form={
                "client_id": client_id,
                "code": query["code"][0],
                "code_verifier": verifier,
                "grant_type": "authorization_code",
                "redirect_uri": callback,
                "resource": resource,
            },
        )

        exchange.expect(200, "Exchange MCP authorization code")
        tokens = exchange.json()
        require(
            tokens.get("token_type") == "Bearer" and tokens.get("scope") == "mcp",
            "Unexpected OAuth token type or scope",
        )
        return as_text(tokens["access_token"])

    def rpc(self, method: str, params: dict[str, object], *, token: str | None = None) -> Reply:
        return self.request(
            "/.mcp",
            data={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
            accept="application/json, text/event-stream",
            token=token,
        )

    def call(self, token: str, tool: str, **arguments: object) -> dict[str, object]:
        reply = self.rpc("tools/call", {"name": tool, "arguments": arguments}, token=token)
        reply.expect(200, f"MCP {tool}")
        return as_object(reply.json()["result"])
