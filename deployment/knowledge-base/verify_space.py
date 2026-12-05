"""Check the disposable space at browser HTTP, MCP and volume boundaries."""

import base64
from collections.abc import Callable
from pathlib import Path
from typing import cast

from silverbullet_http import SilverBullet, as_object, as_text, require

NOTES = "fixture-notes"
DECOY = "fixture-decoy"
MEDIA = "media/field-mark.gif"
EDIT = b"\nSmoke edit: the greenhouse key moved to the blue box.\n"


def read_browser(server: SilverBullet, path: str, expected: bytes) -> None:
    reply = server.request(f"/notes/.fs/{path}", browser=True)
    reply.expect(200, "Read private content through signed-in browser HTTP")
    require(reply.body == expected, f"Browser bytes differ: {path}")


def read_note(server: SilverBullet, token: str, page: str, expected: bytes) -> str:
    read = server.call(token, "read", space=NOTES, page=page)
    require(not read.get("isError"), f"MCP could not read {page}")

    note = as_object(read["structuredContent"])
    require(as_text(note["text"]).encode() == expected, f"MCP note differs: {page}")
    return as_text(note["revision"])


def check_media(server: SilverBullet, token: str, expected: bytes) -> None:
    image = server.call(token, "read", space=NOTES, page=MEDIA)
    require(not image.get("isError"), "MCP could not read shared media")

    require(isinstance(image["content"], list), "Expected MCP content blocks")
    blocks = cast(list[object], image["content"])
    require(len(blocks) == 1, "Expected one MCP image block")
    block = as_object(blocks[0])

    require(
        block["type"] == "image" and block["mimeType"] == "image/gif", "Unexpected MCP media type"
    )
    require(
        base64.b64decode(as_text(block["data"]), validate=True) == expected, "MCP media differs"
    )

    read_browser(server, MEDIA, expected)


def verify_space(
    server: SilverBullet,
    username: str,
    password: str,
    fixture: Path,
    volume: Path,
    seed: Callable[[], None],
    restart: Callable[[], None],
) -> None:
    garden = (fixture / "notes/garden.md").read_bytes()
    observatory = (fixture / "notes/observatory.md").read_bytes()
    decoy_note = (fixture / "decoy/decoy.md").read_bytes()
    media = base64.b64decode((fixture / f"notes/{MEDIA}.base64").read_bytes().strip())

    anonymous_browser = server.request(f"/notes/.fs/{MEDIA}")
    require(
        anonymous_browser.status in (302, 303, 307, 401, 403, 404)
        and media not in anonymous_browser.body,
        "Anonymous browser could read private media",
    )
    anonymous_mcp = server.rpc(
        "tools/call",
        {
            "name": "read",
            "arguments": {
                "space": NOTES,
                "page": "garden",
            },
        },
    )

    anonymous_mcp.expect(401, "Anonymous native MCP")
    require(
        anonymous_mcp.headers.get("www-authenticate", "").startswith("Bearer"),
        "Anonymous native MCP did not return an OAuth challenge",
    )

    server.sign_in(username, password)
    browser = server.request("/notes/", browser=True, accept="text/html")
    browser.expect(200, "Open private space in a signed-in browser")
    require("text/html" in browser.headers.get("content-type", ""), "Expected browser HTML")
    read_browser(server, "garden.md", garden)

    token = server.consent(NOTES, DECOY)
    init = server.rpc(
        "initialize",
        {
            "protocolVersion": "2025-11-25",
            "capabilities": {},
            "clientInfo": {"name": "Knowledge Base fixture smoke", "version": "1"},
        },
        token=token,
    )

    init.expect(200, "Initialize native MCP")
    protocol = as_object(init.json()["result"])
    require(protocol["protocolVersion"] == "2025-11-25", "Unexpected MCP protocol version")

    denied = server.call(token, "read", space=DECOY, page="decoy")
    require(
        denied.get("isError") is True and "copper compass" not in repr(denied),
        "MCP read escaped the consented space",
    )

    lua = server.call(token, "lua", space=NOTES, code="return 42")
    require(
        lua.get("isError") is True and "runtime API is not available" in repr(lua),
        "MCP did not reject Lua as unavailable",
    )

    revision = read_note(server, token, "garden", garden)
    read_note(server, token, "observatory", observatory)
    check_media(server, token, media)
    print(
        "Browser and native MCP verified: private HTTP, scoped OAuth, notes, media, Lua disabled",
        flush=True,
    )

    edited = garden + EDIT
    write = server.call(
        token, "write", space=NOTES, page="garden", content=edited.decode(), ifRevision=revision
    )

    require(not write.get("isError"), "MCP could not write the disposable edit")
    read_note(server, token, "garden", edited)
    seed()

    expected = {
        "notes/garden.md": edited,
        "notes/observatory.md": observatory,
        "decoy/decoy.md": decoy_note,
        f"notes/{MEDIA}": media,
    }

    for relative, data in expected.items():
        require((volume / relative).read_bytes() == data, f"Repeat seeding changed {relative}")

    print("Repeat seed preserved the edit and other known bytes in the volume", flush=True)
    restart()
    server.sign_in(username, password)

    read_note(server, token, "garden", edited)
    read_note(server, token, "observatory", observatory)
    read_browser(server, "garden.md", edited)
    check_media(server, token, media)

    for relative, data in expected.items():
        require((volume / relative).read_bytes() == data, f"Restart changed {relative}")

    print("Restart retained the edit, notes, decoy and media in the same volume", flush=True)
