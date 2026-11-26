import os
from pathlib import Path

import httpx

from .composition import create_application


def main() -> None:
    """Run the four-tool MCP service over stdio with operator-owned settings."""
    config = os.environ.get("HONEYFORGE_DISPATCH_CONFIG")

    if not config:
        raise SystemExit("Set HONEYFORGE_DISPATCH_CONFIG to an operator settings file")

    with httpx.Client(
        transport=httpx.HTTPTransport(retries=0), trust_env=False
    ) as client:
        try:
            server = create_application(Path(config), client)
        except (ValueError, OSError):
            raise SystemExit(
                "Dispatch startup failed; check operator settings/storage"
            ) from None

        server.run(transport="stdio", show_banner=False)
