import logging
from collections.abc import AsyncGenerator, Mapping
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from .access import AttentionAccess
from .components.attention_inbox.attention_inbox_component_factories import (
    create_sqlite_attention_inbox_component,
)
from .components.knowledge_base.knowledge_base_component_factories import (
    create_silverbullet_knowledge_base_component,
)
from .configuration import AttentionSettings, KnowledgeBaseSettings
from .http.attention import inbox_routes
from .mcp.attention import publication_server
from .mcp.knowledge_base import knowledge_base_server


def create_application(environment: Mapping[str, str]) -> AttentionAccess:
    settings = AttentionSettings.from_environment(environment)
    knowledge_settings = KnowledgeBaseSettings.from_environment(environment, settings)
    attention_inbox = create_sqlite_attention_inbox_component(settings.db_path)
    # SDK diagnostics can include caller-controlled protocol data; do not log them.
    logging.getLogger("mcp").setLevel(logging.CRITICAL)
    logging.getLogger("fastmcp").setLevel(logging.CRITICAL)
    mcp_app = publication_server(attention_inbox).http_app(
        path="/mcp",
        json_response=True,
        stateless_http=True,
    )

    control = None

    if knowledge_settings is not None:
        knowledge_base = create_silverbullet_knowledge_base_component(
            knowledge_settings.space_url, knowledge_settings.reader_token
        )

        control = (
            knowledge_settings.control_token,
            knowledge_base_server(knowledge_base).http_app(
                path="/mcp", json_response=True, stateless_http=True
            ),
        )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        async with AsyncExitStack() as stack:
            await stack.enter_async_context(mcp_app.lifespan(mcp_app))

            if control is not None:
                control_app = control[1]
                await stack.enter_async_context(control_app.lifespan(control_app))

            yield

    app = FastAPI(lifespan=lifespan, openapi_url=None, docs_url=None, redoc_url=None)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> PlainTextResponse:
        return PlainTextResponse(error.detail, status_code=error.status_code, headers=error.headers)

    app.include_router(inbox_routes(attention_inbox))

    # Forward the exact path without a mount prefix or /mcp/ redirect. A catch-all
    # mount would swallow HTTP method mismatches on the ordinary API routes.
    app.router.routes.append(Route("/mcp", endpoint=mcp_app, methods=["POST", "GET", "DELETE"]))

    return AttentionAccess(app, settings, control)
