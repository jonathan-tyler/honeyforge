import json
from dataclasses import asdict

from fastmcp import FastMCP
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools import Tool, ToolResult
from mcp import types
from starlette.concurrency import run_in_threadpool

from attention_inbox.components.attention_inbox import AttentionInboxComponent, AttentionInboxError


def tool_error(code: str) -> ToolResult:
    result = {"error": code}

    return ToolResult(
        content=[types.TextContent(type="text", text=json.dumps(result))],
        structured_content=result,
        is_error=True,
    )


class PublicationOnly(Middleware):
    async def on_call_tool(
        self,
        context: MiddlewareContext[types.CallToolRequestParams],
        call_next: CallNext[types.CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        if context.message.name != "publish_attention_item":
            return tool_error("unknown_tool")

        return await call_next(context)


def publication_server(attention_inbox: AttentionInboxComponent) -> FastMCP:
    # Component validation owns exact types, byte limits and redacted error codes.
    # A custom Tool retains the explicit wire schema without argument coercion.
    class PublishAttentionItem(Tool):
        async def run(self, arguments: dict[str, object]) -> ToolResult:
            try:
                receipt = await run_in_threadpool(attention_inbox.publish, arguments)
            except AttentionInboxError as error:
                return tool_error(error.code)

            result = asdict(receipt)

            return ToolResult(
                content=[types.TextContent(type="text", text=json.dumps(result))],
                structured_content=result,
            )

    server = FastMCP(
        "attention",
        strict_input_validation=False,
        mask_error_details=True,
        middleware=[PublicationOnly()],
    )

    server.add_tool(
        PublishAttentionItem(
            name="publish_attention_item",
            description="Durably publish an attention item. No approval or execution grant.",
            parameters={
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
            },
        )
    )

    return server
