import os
from pathlib import Path

import httpx

from ..components.assignments import AssignmentUnavailable
from ..components.executions import ExecutionUnavailable
from .composition import create_components


def main() -> None:
    if os.environ.get("DISPATCH_MAINTENANCE_EVENT") != "schedule":
        print("ignored")
        return

    try:
        repository = os.environ["DISPATCH_MAINTENANCE_REPOSITORY"]
        config = Path(os.environ["HONEYFORGE_DISPATCH_CONFIG"])

        with httpx.Client(transport=httpx.HTTPTransport(retries=0), trust_env=False) as client:
            assignments, executions = create_components(
                config, client, maintenance_repository=repository
            )
            result = executions.expire_results(assignments.claimed_target)
            print(result.model_dump_json())
    except (KeyError, ValueError, OSError, AssignmentUnavailable, ExecutionUnavailable):
        raise SystemExit("Trusted Dispatch maintenance is unavailable") from None
