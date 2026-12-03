from pathlib import Path

import httpx
from fastmcp import FastMCP
from pydantic import ValidationError

from ..components.dispatch import DispatchComponent
from ..components.dispatch.dispatch_component_factories import (
    ForgejoDispatchSettings,
    create_forgejo_dispatch_component,
)
from .mcp_server import create_mcp_server


def create_application(config_file: Path, client: httpx.Client) -> FastMCP:
    return create_mcp_server(create_dispatch(config_file, client))


def create_dispatch(
    config_file: Path, client: httpx.Client, *, maintenance_repository: str | None = None
) -> DispatchComponent:
    """Validate operator settings and select component-owned construction.

    The caller owns the HTTP client's lifetime. Production uses a retry-free client.
    """
    try:
        settings = ForgejoDispatchSettings.model_validate_json(config_file.read_bytes())
    except (OSError, ValidationError, ValueError):
        raise ValueError("Dispatch configuration is invalid or unreadable") from None

    return create_forgejo_dispatch_component(
        settings, client, maintenance_repository=maintenance_repository
    )
