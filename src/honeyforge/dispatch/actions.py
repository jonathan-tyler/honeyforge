import os
import signal
from collections.abc import Mapping
from pathlib import Path
from types import FrameType

import httpx

from ..components.assignments import AssignmentUnavailable
from ..components.executions import AssignmentEvent, ExecutionUnavailable
from .composition import create_components


def assignment_event(environment: Mapping[str, str]) -> AssignmentEvent | None:
    # Forgejo calls the Actions trigger "labeled" but serializes "label_updated".
    if environment["DISPATCH_EVENT_ACTION"] != "label_updated":
        return None

    return AssignmentEvent(
        repository=environment["DISPATCH_EVENT_REPOSITORY"],
        issue_number=int(environment["DISPATCH_EVENT_ISSUE"]),
        actor_id=int(environment["DISPATCH_EVENT_ACTOR"]),
        label_id=int(environment["DISPATCH_EVENT_LABEL"]),
    )


def _cancel(_signal: int, _frame: FrameType | None) -> None:
    raise KeyboardInterrupt


def main() -> None:
    signal.signal(signal.SIGTERM, _cancel)

    try:
        event = assignment_event(os.environ)

        if event is None:
            print("ignored")
            return

        config = Path(os.environ["HONEYFORGE_DISPATCH_CONFIG"])

        with httpx.Client(transport=httpx.HTTPTransport(retries=0), trust_env=False) as client:
            assignments, executions = create_components(config, client)
            print(executions.handle_assignment_event(event, assignments.requested_work))
    except KeyboardInterrupt:
        raise SystemExit("Dispatch cancelled; any existing claim is preserved") from None
    except (KeyError, ValueError, OSError, AssignmentUnavailable, ExecutionUnavailable):
        raise SystemExit("Dispatch event or trusted execution is unavailable") from None
