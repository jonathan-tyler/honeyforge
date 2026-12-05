import secrets

from mcp import types
from pydantic import ValidationError
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .configuration import AttentionSettings

TRANSPORT_LIMIT = 128 * 1024


class AttentionAccess:
    def __init__(
        self,
        app: ASGIApp,
        settings: AttentionSettings,
        control_grants: tuple[tuple[str, ASGIApp], ...] = (),
    ) -> None:
        self._app = app
        self._settings = settings
        self._control_grants = control_grants

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        headers: dict[bytes, list[bytes]] = {}

        for key, value in scope["headers"]:
            headers.setdefault(key.lower(), []).append(value)

        hosts = headers.get(b"host", [])
        allowed = [host.encode("ascii") for host in self._settings.allowed_hosts]

        if len(hosts) != 1 or hosts[0] not in allowed or b"origin" in headers:
            await JSONResponse({"error": "forbidden"}, status_code=403)(scope, receive, send)
            return

        path = scope["path"]
        is_mcp = path == "/mcp"
        is_triage = (
            path == "/api/v1/snapshot"
            or path.startswith("/api/v1/items/")
            or path == "/api/v1/groups/importance"
        )
        token = self._settings.publish_token if is_mcp else self._settings.triage_token
        authorization = headers.get(b"authorization", [])
        app = self._app

        if is_mcp and len(authorization) == 1:
            for control_token, control_app in self._control_grants:
                if secrets.compare_digest(
                    authorization[0], f"Bearer {control_token}".encode("ascii")
                ):
                    token = control_token
                    app = control_app
                    break

        if (
            not (is_mcp or is_triage)
            or len(authorization) != 1
            or not secrets.compare_digest(authorization[0], f"Bearer {token}".encode("ascii"))
        ):
            await JSONResponse({"error": "unauthorized"}, status_code=401)(scope, receive, send)
            return

        body = bytearray()

        while True:
            message = await receive()

            if message["type"] == "http.disconnect":
                return

            body.extend(message.get("body", b""))

            if len(body) > TRANSPORT_LIMIT:
                await JSONResponse({"error": "body_too_large"}, status_code=413)(
                    scope, receive, send
                )
                return

            if not message.get("more_body", False):
                break

        if is_mcp and scope["method"] == "POST":
            try:
                # Validate the protocol envelope without reflecting validator input values.
                envelope = types.JSONRPCMessage.model_validate_json(body)

                if isinstance(envelope.root, types.JSONRPCRequest):
                    types.ClientRequest.model_validate(envelope.root.model_dump())
                elif isinstance(envelope.root, types.JSONRPCNotification):
                    types.ClientNotification.model_validate(envelope.root.model_dump())
            except (ValidationError, ValueError):
                await JSONResponse({"error": "invalid_request"}, status_code=400)(
                    scope, receive, send
                )
                return

        async def replay() -> Message:
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await app(scope, replay, send)
