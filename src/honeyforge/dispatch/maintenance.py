import os
from pathlib import Path

import httpx

from ..components.dispatch import DispatchUnavailable
from .composition import create_dispatch


def main() -> None:
    if os.environ.get("DISPATCH_MAINTENANCE_EVENT") != "schedule":
        print("ignored")
        return

    try:
        repository = os.environ["DISPATCH_MAINTENANCE_REPOSITORY"]
        config = Path(os.environ["HONEYFORGE_DISPATCH_CONFIG"])

        with httpx.Client(transport=httpx.HTTPTransport(retries=0), trust_env=False) as client:
            component = create_dispatch(config, client, maintenance_repository=repository)
            print(component.expire_results().model_dump_json())
    except (KeyError, ValueError, OSError, DispatchUnavailable):
        raise SystemExit("Trusted Dispatch maintenance is unavailable") from None
