from typing import Annotated

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field, ValidationError

from .components.dispatch import (
    AssignmentId,
    AssignmentNotFound,
    AssignmentObservation,
    AssignmentResult,
    AssignmentSubmission,
    CommitId,
    Cursor,
    DispatchComponent,
    DispatchOptions,
    DispatchUnavailable,
    ResultView,
    SubmissionOutcome,
)


def create_mcp_server(component: DispatchComponent) -> FastMCP:
    server = FastMCP("honeyforge dispatch", strict_input_validation=True)
    read_annotations = {"readOnlyHint": True, "idempotentHint": True}

    @server.tool(
        output_schema=DispatchOptions.model_json_schema(), annotations=read_annotations
    )
    def get_dispatch_options(cursor: Cursor | None = None) -> dict[str, object]:
        """List permitted operator-configured personal Forgejo source copies and one
        fixed trusted worker. No arbitrary URLs or worker overrides. Pages contain at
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
    ) -> dict[str, object]:
        """Submit fixed UTF-8 instructions (at most 64 KiB) at a complete immutable
        commit from a permitted source. Preserves original instructions independently
        of issue edits in durable storage, creates one issue and requests dispatch via
        its fixed label. submitted confirms issue/request, NOT worker start; partial
        retains known identity with incomplete/unconfirmed dispatch; unknown means
        create is uncertain; rejected means no issue-create write was attempted.
        Never retries create. No idempotency key or deduplication: deliberate later
        submission may duplicate work. Inspect known identity instead of resubmitting.
        No credential, image, command, environment or worker overrides are accepted.
        """
        try:
            submission = AssignmentSubmission(
                source_id=source_id,
                source_commit=source_commit,
                instructions=instructions,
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
        absence. State is waiting only for an observed dispatch request, otherwise
        unknown; this slice does not claim running/finished/failed execution.
        False stop_confirmed proves neither stop nor activity. Source and packet
        availability are independent of state/local existence; unconfirmed stop
        withholds cleanup and a retention deadline. Retention starts only after
        confirmed completion/stop; expiry alone proves neither deletion nor loss.
        """
        try:
            return component.get_assignment(assignment_id).model_dump(exclude_none=True)
        except AssignmentNotFound:
            raise ToolError("not_found") from None
        except DispatchUnavailable:
            raise ToolError(
                "unavailable: assignment storage cannot be observed"
            ) from None

    @server.tool(
        output_schema=AssignmentResult.model_json_schema(), annotations=read_annotations
    )
    def get_assignment_result(
        assignment_id: AssignmentId,
        view: ResultView = "summary",
        cursor: Cursor | None = None,
    ) -> dict[str, object]:
        """Read output availability (default summary), report text pages or packet
        files for a known ID. This slice reports NOT READY, never completed empty
        output. No arbitrary-file reads, inline binaries, tokens or secret URLs.
        Future ready pages are bounded to 16 KiB UTF-8 text or 50 file entries;
        complete reports to 256 KiB and packets to 20 MiB/256 regular files.
        Cursors bind view/content snapshot; invalid/expired cursors fail, not mix
        pages. Source location/result_ref/head_commit and packet artifact_location/
        file_count are omitted while unknown. Published availability is not local
        existence or attempted upload. Read-only; no retries, repair or task reset.
        """
        try:
            return component.get_assignment_result(
                assignment_id, view, cursor
            ).model_dump(exclude_none=True)
        except AssignmentNotFound:
            raise ToolError("not_found") from None
        except DispatchUnavailable:
            raise ToolError(
                "unavailable: assignment storage cannot be observed"
            ) from None
        except ValueError:
            raise ToolError("Invalid or expired result cursor/view") from None

    return server
