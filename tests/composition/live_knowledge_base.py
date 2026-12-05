"""Exercise the running HoneyForge HTTP endpoint using the real FastMCP client."""

import asyncio
import json
import socket
import sys
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast

import httpx
import uvicorn
from fastmcp import Client
from fastmcp.client.transports import ClientTransport
from fastmcp.exceptions import ToolError

from honeyforge.composition import create_application

SEARCH = "search_knowledge_base"
READ = "read_knowledge_base_note"
PUBLISH = "publish_attention_item"
FIXTURE = Path(__file__).resolve().parents[2] / "deployment/knowledge-base/fixture"


@asynccontextmanager
async def running_service(settings: dict[str, str]) -> AsyncGenerator[str]:
    with (
        TemporaryDirectory(prefix="honeyforge-knowledge-") as directory,
        socket.socket() as listener,
    ):
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        application = create_application(
            settings
            | {
                "ATTENTION_DB_PATH": str(Path(directory) / "attention.sqlite"),
                "ATTENTION_ALLOWED_HOSTS": f"127.0.0.1:{port}",
            }
        )
        server = uvicorn.Server(uvicorn.Config(application, log_level="critical", access_log=False))
        task = asyncio.create_task(server.serve(sockets=[listener]))

        try:
            async with asyncio.timeout(10):
                while not server.started:
                    if task.done():
                        raise RuntimeError("HoneyForge exited before readiness")
                    await asyncio.sleep(0.02)

            url = f"http://127.0.0.1:{port}/mcp"
            print(f"HoneyForge listener: {url}", flush=True)
            yield url
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, 10)


async def denied[T: ClientTransport](
    client: Client[T], name: str, arguments: dict[str, object], code: str
) -> None:
    try:
        await client.call_tool(name, arguments)
    except ToolError as error:
        if str(error) != code:
            raise AssertionError(f"Expected tool failure {code}, got a different error") from None
    else:
        raise AssertionError(f"Expected tool failure {code}")


async def check_attention(url: str, publish_token: str) -> None:
    async with Client(url, auth=publish_token) as attention:
        assert [tool.name for tool in await attention.list_tools()] == [PUBLISH]

        for name, arguments in ((SEARCH, {"query": "log"}), (READ, {"reference": "garden"})):
            denied_result = await attention.call_tool(name, arguments, raise_on_error=False)
            assert denied_result.is_error
            assert denied_result.structured_content == {"error": "unknown_tool"}

        receipt = await attention.call_tool(
            PUBLISH,
            {
                "group_key": "live-check",
                "group_label": "Live check",
                "kind": "notice",
                "description": "Synthetic Knowledge Base verification",
            },
        )
        assert receipt.structured_content is not None
        assert set(receipt.structured_content) == {"item_id", "received_at"}


async def verify(configuration: dict[str, str]) -> None:
    publish = "disposable-attention-publisher"
    triage = "disposable-attention-triage"
    attention = {"ATTENTION_PUBLISH_TOKEN": publish, "ATTENTION_TRIAGE_TOKEN": triage}
    control = configuration["KNOWLEDGE_BASE_CONTROL_TOKEN"]
    read_garden: dict[str, object] = {"reference": "garden"}

    async with running_service(attention | configuration) as url:
        async with Client(url, auth=control) as client:
            tools = await client.list_tools()
            assert {tool.name for tool in tools} == {SEARCH, READ}
            assert all(tool.annotations and tool.annotations.readOnlyHint for tool in tools)
            assert (await client.call_tool(PUBLISH, {}, raise_on_error=False)).is_error
            result = await client.call_tool(SEARCH, {"query": "log"})
            assert result.structured_content is not None
            references = cast(list[str], result.structured_content["references"])
            assert set(references) == {"garden", "observatory"} and len(references) == 2

            for reference in references:
                note = await client.call_tool(READ, {"reference": reference})
                assert note.structured_content is not None
                assert set(note.structured_content) == {"reference", "markdown", "media"}
                assert note.structured_content["reference"] == reference
                markdown = cast(str, note.structured_content["markdown"])
                assert markdown.encode() == (FIXTURE / "notes" / f"{reference}.md").read_bytes()
                assert note.structured_content["media"] == [
                    {"reference": "media/field-mark.gif", "media_type": "image/gif"}
                ]

            await denied(client, READ, {"reference": "decoy"}, "not_found")
            await denied(client, READ, {"reference": "../decoy/decoy"}, "invalid_input")

        await check_attention(url, publish)
        async with httpx.AsyncClient(trust_env=False) as http:
            assert (await http.get(url)).status_code == 401
            assert (
                await http.get(url, headers={"Authorization": f"Bearer {triage}"})
            ).status_code == 401
            assert (
                await http.get(
                    url.removesuffix("/mcp") + "/api/v1/snapshot",
                    headers={"Authorization": f"Bearer {control}"},
                )
            ).status_code == 401

    async with running_service(attention) as url:
        await check_attention(url, publish)
        async with httpx.AsyncClient(trust_env=False) as http:
            assert (
                await http.get(url, headers={"Authorization": f"Bearer {control}"})
            ).status_code == 401

    refused = configuration | {"KNOWLEDGE_BASE_READER_TOKEN": "disposable-invalid-reader"}

    async with running_service(attention | refused) as url, Client(url, auth=control) as client:
        await denied(client, READ, read_garden, "refused")

    with socket.socket() as unreachable:
        unreachable.bind(("127.0.0.1", 0))
        unavailable = configuration | {
            "KNOWLEDGE_BASE_SPACE_URL": f"http://127.0.0.1:{unreachable.getsockname()[1]}/notes"
        }

        async with (
            running_service(attention | unavailable) as url,
            Client(url, auth=control) as client,
        ):
            await denied(client, READ, read_garden, "upstream_unavailable")

    print(
        "FastMCP: read-only discovery, both exact notes with image references, decoy excluded, "
        "Attention isolated and unchanged when disabled, missing/refused/unavailable distinguished",
        flush=True,
    )


async def main(configuration: dict[str, str]) -> None:
    async with asyncio.timeout(60):
        await verify(configuration)


if __name__ == "__main__":
    asyncio.run(main(cast(dict[str, str], json.load(sys.stdin))))
