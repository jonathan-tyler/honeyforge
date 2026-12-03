"""Run with the isolated interpreter, never the editable project interpreter."""

import asyncio
import json
import pkgutil
import sys
from pathlib import Path
from sysconfig import get_path

from starlette.types import Message, Scope

import honeyforge
from honeyforge.components.attention_inbox import AttentionInboxComponent, AttentionInboxEntry
from honeyforge.composition import create_application


def main() -> None:
    package_file = honeyforge.__file__

    assert package_file is not None
    assert Path(package_file).resolve().is_relative_to(Path(get_path("purelib")))
    assert AttentionInboxComponent.__module__.startswith("honeyforge.components.attention_inbox")
    assert AttentionInboxEntry.__name__ == "AttentionInboxEntry"
    assert not {"attention_inbox", "attention_index"}.intersection(
        module.name for module in pkgutil.iter_modules()
    )
    application = create_application(
        {
            "ATTENTION_DB_PATH": str(Path.cwd() / "installed.sqlite"),
            "ATTENTION_PUBLISH_TOKEN": "installed-publisher",
            "ATTENTION_TRIAGE_TOKEN": "installed-reader",
        }
    )

    assert callable(application)

    async def exercise() -> None:
        scope: Scope = {
            "type": "http",
            "http_version": "1.1",
            "method": "PUT",
            "scheme": "http",
            "path": "/api/v1/groups/importance",
            "query_string": b"",
            "headers": [
                (b"host", b"localhost:8080"),
                (b"authorization", b"Bearer installed-reader"),
            ],
        }

        messages: list[Message] = []

        async def receive() -> Message:
            return {
                "type": "http.request",
                "body": b'{"group_key":"missing","importance":"high"}',
                "more_body": False,
            }

        async def send(message: Message) -> None:
            messages.append(message)

        await application(scope, receive, send)

        assert messages[0]["status"] == 404
        assert json.loads(messages[1]["body"]) == {"error": "not_found"}

    asyncio.run(exercise())

    assert not any(
        name == "attention_index" or name.startswith("attention_index.") for name in sys.modules
    )
    print(f"Installed public discovery and server construction passed: {package_file}")


if __name__ == "__main__":
    main()
