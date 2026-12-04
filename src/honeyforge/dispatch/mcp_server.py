from pathlib import Path
from typing import Annotated

import httpx
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field, ValidationError

from ..components.assignments import (
    AssignmentId,
    AssignmentNotFound,
    AssignmentObservation,
    AssignmentResult,
    AssignmentsComponent,
    AssignmentSubmission,
    AssignmentUnavailable,
    CommitId,
    Cursor,
    DispatchOptions,
    ResultView,
    SubmissionOutcome,
)
from ..components.executions import ExecutionId
from .composition import create_components


def create_application(config_file: Path, client: httpx.Client) -> FastMCP:
    assignments, _ = create_components(config_file, client)

    return create_mcp_server(assignments)


def create_mcp_server(component: AssignmentsComponent) -> FastMCP:
    server = FastMCP("honeyforge dispatch", strict_input_validation=True)
    read_annotations = {"readOnlyHint": True, "idempotentHint": True}

    @server.tool(output_schema=DispatchOptions.model_json_schema(), annotations=read_annotations)
    def get_dispatch_options(cursor: Cursor | None = None) -> dict[str, object]:
        """List permitted personal Forgejo source copies, enabled operator-configured
        execution IDs, and the default execution ID. Pages contain at
        most 50 sources. Pass next_cursor unchanged; altered, expired, restarted or
        wrong-snapshot cursors fail. Read-only; never launches or repairs anything.
        """
        try:
            return component.get_dispatch_options(cursor).model_dump(exclude_none=True)
        except ValueError:
            raise ToolError("Invalid or expired source cursor") from None

    @server.tool(
        output_schema=SubmissionOutcome.model_json_schema(),
        annotations={"readOnlyHint": False, "idempotentHint": False},
    )
    def submit_assignment(
        source_id: Annotated[str, Field(min_length=1, max_length=128)],
        source_commit: CommitId,
        instructions: Annotated[str, Field(min_length=1, max_length=65536)],
        execution_id: ExecutionId | None = None,
    ) -> dict[str, object]:
        """Submit fixed UTF-8 instructions (at most 64 KiB) at a complete immutable
        commit from a permitted source. Preserves original instructions independently
        of issue edits in durable storage, creates one issue, and requests dispatch
        via its fixed label only after confirming the frozen input package. submitted
        confirms issue/request, NOT worker start; partial retains the known identity
        with incomplete/unconfirmed publication or dispatch. unknown means create
        is uncertain; rejected means no issue-create write was attempted. No write
        retries, idempotency key or deduplication: deliberate later
        submission may duplicate work. Inspect known identity instead of resubmitting.
        Omit execution_id for the operator's Host/VM default, or select a discovered
        execution ID. Paths, credentials, images, commands and environment are operator-only.
        """
        try:
            submission = AssignmentSubmission(
                source_id=source_id,
                source_commit=source_commit,
                instructions=instructions,
                execution_id=execution_id,
            )
        except ValidationError:
            return SubmissionOutcome(
                outcome="rejected", message="Invalid fixed input; create not attempted"
            ).model_dump(exclude_none=True)

        return component.submit_assignment(submission).model_dump(exclude_none=True)

    @server.tool(
        output_schema=AssignmentObservation.model_json_schema(),
        annotations=read_annotations,
    )
    def get_assignment(assignment_id: AssignmentId) -> dict[str, object]:
        """Observe a known opaque assignment ID without writes, launch, repair or
        reset. Local authoritative absence is not_found, dependency failure is not
        absence. Waiting requires an observed dispatch request. Finished describes
        the task, not arrival of either output.
        False stop_confirmed proves neither stop nor activity. Source and packet
        availability are independent of state/local existence; unconfirmed stop
        withholds cleanup and a retention deadline. Retention starts only after
        confirmed completion/stop; expiry alone proves neither deletion nor loss.
        """
        try:
            return component.get_assignment(assignment_id).model_dump(exclude_none=True)
        except AssignmentNotFound:
            raise ToolError("not_found") from None
        except AssignmentUnavailable:
            raise ToolError("unavailable: assignment storage cannot be observed") from None

    @server.tool(output_schema=AssignmentResult.model_json_schema(), annotations=read_annotations)
    def get_assignment_result(
        assignment_id: AssignmentId,
        view: ResultView = "summary",
        cursor: Cursor | None = None,
    ) -> dict[str, object]:
        """Read output availability (default summary), report text pages or packet
        files for a known ID. Content is returned only for a readable published
        packet. No arbitrary-file reads, inline binaries, tokens or secret URLs.
        Pages are bounded to 16 KiB UTF-8 text or 50 file entries;
        complete reports to 256 KiB and packets to 20 MiB/256 regular files.
        Cursors bind view/content snapshot; invalid/expired cursors fail, not mix
        pages. Source location/result_ref/head_commit and packet artifact_location/
        file_count are omitted while unknown. Published availability is not local
        existence or attempted upload. Read-only; no retries, repair or task reset.
        """
        try:
            return component.get_assignment_result(assignment_id, view, cursor).model_dump(
                exclude_none=True
            )
        except AssignmentNotFound:
            raise ToolError("not_found") from None
        except AssignmentUnavailable:
            raise ToolError("unavailable: assignment storage cannot be observed") from None
        except ValueError:
            raise ToolError("Invalid or expired result cursor/view") from None

    return server
