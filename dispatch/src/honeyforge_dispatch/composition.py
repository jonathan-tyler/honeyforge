from pathlib import Path

import httpx
from fastmcp import FastMCP
from pydantic import ValidationError

from .components.dispatch.dispatch_component_factories import (
    ForgejoDispatchSettings,
    create_forgejo_dispatch_component,
)
from .mcp_server import create_mcp_server


def create_application(config_file: Path, client: httpx.Client) -> FastMCP:
    """Validate operator settings and select component-owned construction.

    The caller owns the HTTP client's lifetime. Production uses a retry-free client.
    """
    try:
        settings = ForgejoDispatchSettings.model_validate_json(config_file.read_bytes())
    except (OSError, ValidationError, ValueError):
        raise ValueError("Dispatch configuration is invalid or unreadable") from None

    component = create_forgejo_dispatch_component(settings, client)
    return create_mcp_server(component)
