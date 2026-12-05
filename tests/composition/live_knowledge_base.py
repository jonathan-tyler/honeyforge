"""Exercise the running HoneyForge HTTP endpoint using the real FastMCP client."""

import asyncio
import json
import socket
import sys
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from hashlib import sha256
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
PREVIEW = "preview_knowledge_base_note_change"
APPLY = "apply_knowledge_base_note_change"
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

        for name, arguments in (
            (SEARCH, {"query": "log"}),
            (READ, {"reference": "garden"}),
            (PREVIEW, {"reference": "garden", "change": {"operation": "create", "markdown": ""}}),
            (APPLY, {"reference": "garden", "preview_id": "missing"}),
        ):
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


async def result[T: ClientTransport](
    client: Client[T], name: str, arguments: dict[str, object]
) -> dict[str, object]:
    response = await client.call_tool(name, arguments)
    assert response.structured_content is not None
    return response.structured_content


async def preview[T: ClientTransport](
    client: Client[T], reference: str, change: dict[str, str]
) -> dict[str, object]:
    return await result(client, PREVIEW, {"reference": reference, "change": change})


async def apply[T: ClientTransport](
    client: Client[T], pending: dict[str, object], expected: str
) -> None:
    # This sequence mechanically confirms synthetic input only. Real Control must ask its User.
    reference = pending["reference"]
    receipt = await result(
        client, APPLY, {"reference": reference, "preview_id": pending["preview_id"]}
    )

    assert receipt == {"reference": reference, "markdown": expected, "status": "verified"}


async def check_provider_conditions[T: ClientTransport](
    client: Client[T], reader: Client[T], settings: dict[str, str]
) -> None:
    original = (FIXTURE / "notes/observatory.md").read_bytes()
    replacement = b"# Observatory log\n\nAn independently saved telescope booking.\n"
    occupied = b"# Independently created note\n"
    edit = await preview(
        client, "observatory", {"operation": "edit_body", "before": "Thursday", "after": "Friday"}
    )

    create = await preview(client, "occupied", {"operation": "create", "markdown": "Duplicate"})
    assert edit["expected_sha256"] == sha256(original).hexdigest()
    initial = await result(reader, READ, {"reference": "observatory"})
    assert initial["markdown"] == original.decode()
    await denied(reader, READ, {"reference": "occupied"}, "not_found")

    origin = settings["KNOWLEDGE_BASE_SPACE_URL"]
    headers = {
        "Authorization": f"Bearer {settings['KNOWLEDGE_BASE_WRITER_TOKEN']}",
        "Accept": "application/octet-stream",
    }

    async with httpx.AsyncClient(trust_env=False, headers=headers, timeout=5) as http:
        note_url = f"{origin}/.fs/observatory.md"
        fetched = await http.get(note_url)

        assert fetched.status_code == 200 and fetched.content == original
        assert fetched.headers["etag"] == f'"sha256:{sha256(original).hexdigest()}"'

        intervening = await http.put(
            note_url, content=replacement, headers={"If-Match": fetched.headers["etag"]}
        )

        assert intervening.status_code == 200
        assert intervening.headers["etag"] == f'"sha256:{sha256(replacement).hexdigest()}"'
        created = await http.put(
            f"{origin}/.fs/occupied.md", content=occupied, headers={"If-None-Match": "*"}
        )

        assert created.status_code == 200
        rejected_edit = await http.put(
            note_url, content=original, headers={"If-Match": fetched.headers["etag"]}
        )

        rejected_create = await http.put(
            f"{origin}/.fs/occupied.md", content=b"Duplicate", headers={"If-None-Match": "*"}
        )

        assert rejected_edit.status_code == 412 and rejected_create.status_code == 412

        for pending in (edit, create):
            await denied(
                client,
                APPLY,
                {"reference": pending["reference"], "preview_id": pending["preview_id"]},
                "stale",
            )

        assert (await http.get(note_url)).content == replacement
        assert (await http.get(f"{origin}/.fs/occupied.md")).content == occupied

    assert (await result(reader, READ, {"reference": "observatory"}))["markdown"] == (
        replacement.decode()
    )
    assert (await result(reader, READ, {"reference": "occupied"}))["markdown"] == occupied.decode()
    print(
        "SilverBullet file API: matching and absent guards accepted; stale guards both 412",
        flush=True,
    )


async def check_writes(url: str, settings: dict[str, str]) -> None:
    reference = "field/field-report"
    original = "# Field report\n\nThe brass marker is near the gate.\n"
    edited = "# Field report\n\nThe blue marker is near the gate.\n"
    linked = "# Field report\n\nThe blue marker is near the gate.\n\n![](../media/field-mark.gif)\n"
    create = {"operation": "create", "markdown": original}
    link = {"operation": "link_media", "media_reference": "media/field-mark.gif"}

    async with (
        Client(url, auth=settings["KNOWLEDGE_BASE_WRITE_CONTROL_TOKEN"]) as client,
        Client(url, auth=settings["KNOWLEDGE_BASE_CONTROL_TOKEN"]) as reader,
    ):
        tools = {tool.name: tool.annotations for tool in await client.list_tools()}

        assert set(tools) == {SEARCH, READ, PREVIEW, APPLY}
        preview_annotation = tools[PREVIEW]
        apply_annotation = tools[APPLY]

        assert preview_annotation and preview_annotation.readOnlyHint is True
        assert apply_annotation and apply_annotation.readOnlyHint is False
        assert {tool.name for tool in await reader.list_tools()} == {SEARCH, READ}

        await denied(client, APPLY, {"reference": reference, "preview_id": "missing"}, "refused")
        await denied(client, PREVIEW, {"reference": "../decoy/decoy", "change": create}, "refused")
        await denied(
            client, PREVIEW, {"reference": "Library/Std/example", "change": create}, "refused"
        )

        await denied(
            client,
            PREVIEW,
            {
                "reference": "field/no-executable-markdown",
                "change": {"operation": "create", "markdown": "```space-lua\n```\n"},
            },
            "refused",
        )

        pending = await preview(client, reference, create)

        assert pending["reference"] == reference and pending["expected_sha256"] is None
        assert pending["delta"] == {"offset": 0, "removed": "", "inserted": original}
        arguments = {"reference": reference, "preview_id": pending["preview_id"]}

        for name, request in (
            (PREVIEW, {"reference": reference, "change": create}),
            (APPLY, arguments),
        ):
            assert (await reader.call_tool(name, request, raise_on_error=False)).is_error

        await denied(client, APPLY, arguments | {"reference": "garden"}, "refused")
        await denied(reader, READ, {"reference": reference}, "not_found")
        await apply(client, pending, original)
        await denied(client, PREVIEW, {"reference": reference, "change": create}, "stale")
        assert (await result(reader, READ, {"reference": reference}))["markdown"] == original

        pending = await preview(
            client, reference, {"operation": "edit_body", "before": "brass", "after": "blue"}
        )

        assert pending["expected_sha256"] == sha256(original.encode()).hexdigest()
        assert pending["delta"] == {"offset": 20, "removed": "brass", "inserted": "blue"}
        assert (await result(reader, READ, {"reference": reference}))["markdown"] == original
        await apply(client, pending, edited)
        assert (await result(reader, READ, {"reference": reference}))["markdown"] == edited

        await denied(
            client,
            PREVIEW,
            {"reference": reference, "change": link | {"media_reference": "media/missing.gif"}},
            "refused",
        )

        pending = await preview(client, reference, link)

        assert pending["delta"] == {
            "offset": len(edited),
            "removed": "",
            "inserted": "\n![](../media/field-mark.gif)\n",
        }
        assert (await result(reader, READ, {"reference": reference}))["markdown"] == edited
        await apply(client, pending, linked)
        await denied(
            client, APPLY, {"reference": reference, "preview_id": pending["preview_id"]}, "refused"
        )

        noop = await preview(client, reference, link)
        assert noop["delta"] == {"offset": len(linked), "removed": "", "inserted": ""}
        await apply(client, noop, linked)

        reread = await result(reader, READ, {"reference": reference})
        assert reread["markdown"] == linked
        assert reread["media"] == [{"reference": "media/field-mark.gif", "media_type": "image/gif"}]
        await check_provider_conditions(client, reader, settings)

    print(
        "FastMCP writes: exact preview/create/edit/link/readback, one-time preview, "
        "read-only and out-of-scope refusals, create race and intervening edit both stale",
        flush=True,
    )


async def verify(configuration: dict[str, str]) -> None:
    publish = "disposable-attention-publisher"
    triage = "disposable-attention-triage"
    attention = {"ATTENTION_PUBLISH_TOKEN": publish, "ATTENTION_TRIAGE_TOKEN": triage}
    control = configuration["KNOWLEDGE_BASE_CONTROL_TOKEN"]
    write_control = configuration["KNOWLEDGE_BASE_WRITE_CONTROL_TOKEN"]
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
            for control_grant in (control, write_control):
                response = await http.get(
                    url.removesuffix("/mcp") + "/api/v1/snapshot",
                    headers={"Authorization": f"Bearer {control_grant}"},
                )

                assert response.status_code == 401

            for provider_grant in ("KNOWLEDGE_BASE_READER_TOKEN", "KNOWLEDGE_BASE_WRITER_TOKEN"):
                response = await http.get(
                    url, headers={"Authorization": f"Bearer {configuration[provider_grant]}"}
                )

                assert response.status_code == 401

        await check_writes(url, configuration)

    read_only = {
        key: value
        for key, value in configuration.items()
        if key not in {"KNOWLEDGE_BASE_WRITER_TOKEN", "KNOWLEDGE_BASE_WRITE_CONTROL_TOKEN"}
    }

    async with running_service(attention | read_only) as url:
        async with (
            Client(url, auth=control) as reader,
            httpx.AsyncClient(trust_env=False) as http,
        ):
            assert {tool.name for tool in await reader.list_tools()} == {SEARCH, READ}
            assert (
                await http.get(url, headers={"Authorization": f"Bearer {write_control}"})
            ).status_code == 401

    async with running_service(attention) as url:
        await check_attention(url, publish)
        async with httpx.AsyncClient(trust_env=False) as http:
            assert (
                await http.get(url, headers={"Authorization": f"Bearer {control}"})
            ).status_code == 401

    refused = read_only | {"KNOWLEDGE_BASE_READER_TOKEN": "disposable-invalid-reader"}

    async with running_service(attention | refused) as url, Client(url, auth=control) as client:
        await denied(client, READ, read_garden, "refused")

    with socket.socket() as unreachable:
        unreachable.bind(("127.0.0.1", 0))
        unavailable = read_only | {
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
