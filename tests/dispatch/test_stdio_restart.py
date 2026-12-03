import json
import sqlite3
import sys
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import httpx
from fastmcp import Client
from fastmcp.client.transports import StdioTransport

from .forgejo_substitute import (
    COMMIT,
    INSTRUCTIONS,
    ForgejoSubstitute,
    payload,
    write_settings,
)


@contextmanager
def serve_substitute(substitute: ForgejoSubstitute) -> Generator[str]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.reply()

        def do_POST(self) -> None:
            self.reply()

        def do_PUT(self) -> None:
            self.reply()

        def reply(self) -> None:
            content = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            request = httpx.Request(
                self.command,
                "http://127.0.0.1" + self.path,
                headers=dict(self.headers),
                content=content,
            )

            response = substitute.handle(request)
            self.send_response(response.status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response.content)))
            self.end_headers()
            self.wfile.write(response.content)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


async def test_stdio_process_restart_preserves_original_input_and_known_identity(
    tmp_path: Path,
) -> None:
    substitute = ForgejoSubstitute()
    config = write_settings(tmp_path)
    executable = str(Path(sys.executable).parent / "honeyforge-dispatch")

    with serve_substitute(substitute) as origin:
        settings: dict[str, object] = json.loads(config.read_text())
        settings["base_url"] = origin
        config.write_text(json.dumps(settings))

        first_transport = StdioTransport(
            executable,
            [],
            env={"HONEYFORGE_DISPATCH_CONFIG": str(config)},
            cwd=str(tmp_path),
            keep_alive=False,
        )

        async with Client(first_transport, timeout=15) as client:
            assert {tool.name for tool in await client.list_tools()} == {
                "get_dispatch_options",
                "submit_assignment",
                "get_assignment",
                "get_assignment_result",
            }
            submitted = await client.call_tool(
                "submit_assignment",
                {
                    "source_id": "source-000",
                    "source_commit": COMMIT,
                    "instructions": INSTRUCTIONS,
                },
            )

            assert payload(submitted)["outcome"] == "submitted"
            identity = payload(submitted)["assignment_id"]

        (original_input,) = substitute.inputs.values()
        substitute.issues[1]["body"] = "edited while service is stopped"
        restarted_transport = StdioTransport(
            executable,
            [],
            env={"HONEYFORGE_DISPATCH_CONFIG": str(config)},
            cwd=str(tmp_path),
            keep_alive=False,
        )

        async with Client(restarted_transport, timeout=15) as client:
            observed = await client.call_tool("get_assignment", {"assignment_id": identity})
            result = await client.call_tool("get_assignment_result", {"assignment_id": identity})

            assert payload(observed)["source_commit"] == COMMIT
            assert payload(observed)["state"] == "waiting"
            assert payload(result)["view"] == "summary"
            assert payload(result)["source"]["status"] == "not_ready"

    with sqlite3.connect(tmp_path / "assignments.sqlite3") as database:
        row = database.execute("SELECT submission_json FROM assignments").fetchone()

    assert json.loads(row[0])["instructions"] == INSTRUCTIONS
    assert list(substitute.inputs.values()) == [original_input]
    assert json.loads(original_input)["instructions"] == INSTRUCTIONS
    assert substitute.creates == substitute.dispatches == 1
