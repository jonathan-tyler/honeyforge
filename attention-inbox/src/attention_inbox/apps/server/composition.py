import logging
from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from attention_inbox.components.attention_inbox.attention_inbox_component_factories import (
    create_sqlite_attention_inbox_component,
)

from .access import AttentionAccess
from .configuration import AttentionSettings
from .inbox_controller import inbox_routes
from .inbox_mcp import publication_server


def create_application(environment: Mapping[str, str]) -> AttentionAccess:
    settings = AttentionSettings.from_environment(environment)
    attention_inbox = create_sqlite_attention_inbox_component(settings.db_path)
    # SDK diagnostics can include caller-controlled protocol data; do not log them.
    logging.getLogger("mcp").setLevel(logging.CRITICAL)
    logging.getLogger("fastmcp").setLevel(logging.CRITICAL)
    mcp_app = publication_server(attention_inbox).http_app(
        path="/mcp",
        json_response=True,
        stateless_http=True,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        async with mcp_app.lifespan(mcp_app):
            yield

    app = FastAPI(lifespan=lifespan, openapi_url=None, docs_url=None, redoc_url=None)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> PlainTextResponse:
        return PlainTextResponse(error.detail, status_code=error.status_code, headers=error.headers)

    app.include_router(inbox_routes(attention_inbox))

    # Forward the exact path without a mount prefix or /mcp/ redirect. A catch-all
    # mount would swallow HTTP method mismatches on the ordinary API routes.
    app.router.routes.append(Route("/mcp", endpoint=mcp_app, methods=["POST", "GET", "DELETE"]))

    return AttentionAccess(app, settings)
