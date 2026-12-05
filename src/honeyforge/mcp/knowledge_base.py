from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.tools import ToolResult
from starlette.concurrency import run_in_threadpool

from honeyforge.components.knowledge_base import (
    AppliedNoteChange,
    KnowledgeBaseComponent,
    KnowledgeBaseError,
    Note,
    NoteChange,
    NotePreview,
)


def knowledge_base_server(
    knowledge_base: KnowledgeBaseComponent, *, write: bool = False
) -> FastMCP:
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

    if write:
        _register_write_tools(server, knowledge_base)

    return server


def _register_write_tools(server: FastMCP, knowledge_base: KnowledgeBaseComponent) -> None:
    @server.tool(annotations={"readOnlyHint": True})
    async def preview_knowledge_base_note_change(reference: str, change: NoteChange) -> NotePreview:
        """Preview a note creation, body replacement, or existing image link without writing."""
        try:
            return await run_in_threadpool(knowledge_base.preview, reference, change)
        except KnowledgeBaseError as error:
            raise ToolError(error.code) from None

    @server.tool(annotations={"readOnlyHint": False, "destructiveHint": True})
    async def apply_knowledge_base_note_change(
        reference: str, preview_id: str
    ) -> AppliedNoteChange:
        """Apply a matching preview once. Obtain actual user confirmation of that preview first."""
        try:
            return await run_in_threadpool(knowledge_base.apply, reference, preview_id)
        except KnowledgeBaseError as error:
            raise ToolError(error.code) from None
