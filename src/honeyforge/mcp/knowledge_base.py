from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.tools import ToolResult
from starlette.concurrency import run_in_threadpool

from honeyforge.components.knowledge_base import KnowledgeBaseComponent, KnowledgeBaseError, Note


def knowledge_base_server(knowledge_base: KnowledgeBaseComponent) -> FastMCP:
    server = FastMCP("knowledge-base", mask_error_details=True)

    @server.tool(annotations={"readOnlyHint": True})
    async def search_knowledge_base(query: str) -> ToolResult:
        """Search the private Knowledge Base and return matching note references."""
        try:
            references = await run_in_threadpool(knowledge_base.search, query)
        except KnowledgeBaseError as error:
            raise ToolError(error.code) from None

        return ToolResult(structured_content={"references": list(references)})

    @server.tool(annotations={"readOnlyHint": True})
    async def read_knowledge_base_note(reference: str) -> Note:
        """Read exact Markdown and resolve its existing local image references."""
        try:
            return await run_in_threadpool(knowledge_base.read, reference)
        except KnowledgeBaseError as error:
            raise ToolError(error.code) from None

    return server
