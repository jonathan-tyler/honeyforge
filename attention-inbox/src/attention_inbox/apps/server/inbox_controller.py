import json
from collections.abc import Callable
from dataclasses import asdict
from typing import cast

from fastapi import APIRouter
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse

from attention_inbox.components.attention_inbox import (
    AttentionGroup,
    AttentionInboxComponent,
    AttentionInboxEntry,
    AttentionInboxError,
)


def unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}

    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate field")

        result[key] = value

    return result


def reject_constant(value: str) -> object:
    raise ValueError("non-JSON constant")


def inbox_routes(attention_inbox: AttentionInboxComponent) -> APIRouter:
    router = APIRouter()

    @router.api_route("/api/v1/snapshot", methods=["GET", "HEAD"])
    async def snapshot() -> JSONResponse:
        try:
            return JSONResponse(asdict(await run_in_threadpool(attention_inbox.snapshot)))
        except AttentionInboxError as error:
            return JSONResponse({"error": error.code}, status_code=503)

    @router.api_route("/api/v1/items/{item_id}", methods=["GET", "HEAD"])
    async def get_entry(request: Request) -> JSONResponse:
        try:
            entry = await run_in_threadpool(
                attention_inbox.get_entry, request.path_params["item_id"]
            )
        except AttentionInboxError as error:
            return JSONResponse({"error": error.code}, status_code=503)

        if entry is None:
            return JSONResponse({"error": "not_found"}, status_code=404)

        return JSONResponse(asdict(entry))

    async def update(
        request: Request,
        fields: set[str],
        operation: Callable[[dict[str, object]], AttentionInboxEntry | AttentionGroup],
    ) -> JSONResponse:
        try:
            decoded = json.loads(
                (await request.body()).decode("utf-8"),
                object_pairs_hook=unique_object,
                parse_constant=reject_constant,
            )

            if not isinstance(decoded, dict) or decoded.keys() != fields:
                raise ValueError("invalid fields")

            values = cast(dict[str, object], decoded)
            result = await run_in_threadpool(operation, values)
        except (ValueError, UnicodeError, RecursionError):
            return JSONResponse({"error": "invalid_input"}, status_code=400)
        except AttentionInboxError as error:
            code = {"invalid_input": 400, "not_found": 404}.get(error.code, 503)
            return JSONResponse({"error": error.code}, status_code=code)

        return JSONResponse(asdict(result))

    @router.put("/api/v1/items/{item_id}/seen")
    async def seen(request: Request) -> JSONResponse:
        return await update(
            request,
            {"seen"},
            lambda values: attention_inbox.set_seen(request.path_params["item_id"], values["seen"]),
        )

    @router.put("/api/v1/items/{item_id}/actioned")
    async def actioned(request: Request) -> JSONResponse:
        return await update(
            request,
            {"actioned"},
            lambda values: attention_inbox.set_actioned(
                request.path_params["item_id"], values["actioned"]
            ),
        )

    @router.put("/api/v1/groups/importance")
    async def importance(request: Request) -> JSONResponse:
        return await update(
            request,
            {"group_key", "importance"},
            lambda values: attention_inbox.set_importance(
                values["group_key"], values["importance"]
            ),
        )

    return router
