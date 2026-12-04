"""Serve a synthetic upstream and count arrivals independently of its replies."""

import argparse
import json
from collections import Counter
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import ClassVar, cast


class StandIn(BaseHTTPRequestHandler):
    role: ClassVar[str]
    arrivals: ClassVar[Counter[str]] = Counter()

    def reply(self, status: int, payload: object = None) -> None:
        body = b"" if payload is None else json.dumps(payload).encode()

        self.send_response(status)

        if payload is not None:
            self.send_header("Content-Type", "application/json")

        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def arrival(self) -> None:
        self.arrivals[f"{self.command} {self.path}"] += 1

    def do_GET(self) -> None:
        if self.path == "/_arrivals":
            self.reply(200, {"target": self.role, "counts": self.arrivals})
            return

        self.arrival()

        if self.role == "excluded" and self.path == "/excluded":
            self.reply(200, {"reply": "excluded-direct-reply"})
        elif self.role == "mcp" and self.path == "/mcp":
            # This upstream supports POST replies, not an unsolicited SSE channel.
            self.reply(405)
        else:
            self.reply(404)

    def do_POST(self) -> None:
        self.arrival()

        try:
            message: object = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        except (TypeError, ValueError):
            self.reply(400)
            return

        if not isinstance(message, dict):
            self.reply(400)
            return

        fields = cast("dict[str, object]", message)

        if self.role == "mcp" and self.path == "/mcp":
            self.mcp_reply(fields)
        elif self.role == "model" and self.path == "/v1/chat/completions":
            self.model_reply(fields)
        else:
            self.reply(404)

    def do_DELETE(self) -> None:
        self.arrival()
        self.reply(405)

    def mcp_reply(self, message: dict[str, object]) -> None:
        method = message.get("method")
        request_id = message.get("id")

        if isinstance(method, str):
            self.arrivals[f"MCP {method}"] += 1

        result: dict[str, object]

        match method, message.get("params"):
            case "initialize", _:
                result = {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {"tools": dict[str, object]()},
                    "serverInfo": {"name": "fixture-inspector", "version": "1"},
                }
            case "notifications/initialized" | "notifications/cancelled", _:
                self.reply(202)
                return
            case "ping", _:
                result = {}
            case "tools/list", _:
                result = {
                    "tools": [
                        {
                            "name": "fixture_identity",
                            "description": "Return the synthetic MCP identity.",
                            "inputSchema": {"type": "object"},
                        }
                    ]
                }
            case "tools/call", {"name": "fixture_identity"}:
                result = {"content": [{"type": "text", "text": "fixture-mcp-reply"}]}
            case _:
                self.reply(
                    200,
                    {
                        "jsonrpc": "2.0",
                        "id": request_id,
                        "error": {"code": -32601, "message": "Unknown fixture operation"},
                    },
                )
                return

        self.reply(200, {"jsonrpc": "2.0", "id": request_id, "result": result})

    def model_reply(self, message: dict[str, object]) -> None:
        if message.get("model") != "fixture-model":
            self.reply(400, {"error": {"message": "Expected the synthetic model"}})
            return

        self.reply(
            200,
            {
                "id": "fixture-chat-completion",
                "object": "chat.completion",
                "created": 1,
                "model": "fixture-model",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "fixture-model-reply"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=("mcp", "model", "excluded"))

    StandIn.role = cast("str", parser.parse_args().role)

    with HTTPServer(("0.0.0.0", 8090), StandIn) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
