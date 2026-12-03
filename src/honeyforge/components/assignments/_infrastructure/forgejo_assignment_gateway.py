import json

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .._core.assignment_records import AssignmentRecord, AssignmentUnavailable


class ForgejoLabel(BaseModel):
    id: int = Field(gt=0)


class ForgejoIssue(BaseModel):
    model_config = ConfigDict(strict=True)
    number: int = Field(gt=0)
    labels: list[ForgejoLabel]


class ForgejoCreatedIssue(BaseModel):
    model_config = ConfigDict(strict=True)
    number: int = Field(gt=0)


class ForgejoCommit(BaseModel):
    sha: str


class ForgejoAssignmentGateway:
    def __init__(
        self,
        client: httpx.Client,
        base_url: str,
        token: str,
        dispatch_repository: str,
        dispatch_label: int,
    ) -> None:
        self._client = client
        self._base_url = base_url.rstrip("/")
        self._headers = {
            "Authorization": f"token {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        self._issues = f"repos/{dispatch_repository}/issues"
        self._input_packages = f"/api/packages/{dispatch_repository.split('/')[0]}/generic"
        self._dispatch_label = dispatch_label

    def _request(self, method: str, path: str, body: object | None = None) -> tuple[int, bytes]:
        content = None if body is None else json.dumps(body).encode()
        return self._exchange(method, f"/api/v1/{path}", content)

    def _exchange(self, method: str, path: str, content: bytes | None) -> tuple[int, bytes]:
        try:
            # No redirects, transport retries or response-driven write retries.
            with self._client.stream(
                method,
                f"{self._base_url}{path}",
                headers=self._headers,
                content=content,
                extensions={},
                follow_redirects=False,
                timeout=10,
            ) as response:
                chunks: list[bytes] = []
                size = 0

                for chunk in response.iter_bytes():
                    size += len(chunk)

                    if size > 1024 * 1024:
                        raise AssignmentUnavailable("Forgejo response exceeds intake bound")

                    chunks.append(chunk)

                return response.status_code, b"".join(chunks)
        except httpx.HTTPError:
            raise AssignmentUnavailable("Forgejo response unconfirmed") from None

    def source_exists(self, repository: str, commit: str) -> bool:
        status, body = self._request("GET", f"repos/{repository}/git/commits/{commit}")

        if status == 404:
            return False

        if status != 200:
            raise AssignmentUnavailable("Source unavailable")

        try:
            return ForgejoCommit.model_validate_json(body).sha == commit
        except ValidationError:
            raise AssignmentUnavailable("Source response unreadable") from None

    def create_issue(self, record: AssignmentRecord) -> int:
        payload = {
            "title": f"Dispatch {record.assignment_id}",
            "body": record.submission.model_dump_json(),
        }

        status, body = self._request("POST", self._issues, payload)

        if status != 201:
            raise AssignmentUnavailable("Issue creation unconfirmed")

        try:
            return ForgejoCreatedIssue.model_validate_json(body).number
        except ValidationError:
            raise AssignmentUnavailable("Issue creation response unreadable") from None

    def _input_path(self, assignment_id: str) -> str:
        return f"{self._input_packages}/dispatch-input/{assignment_id}/input.json"

    def publish_input(self, assignment_id: str, content: bytes) -> bool:
        status, _ = self._exchange("PUT", self._input_path(assignment_id), content)
        return status == 201 and self.input_matches(assignment_id, content)

    def input_matches(self, assignment_id: str, content: bytes) -> bool:
        status, observed = self._exchange("GET", self._input_path(assignment_id), None)

        if status not in (200, 404):
            raise AssignmentUnavailable("Frozen input observation unconfirmed")

        return status == 200 and observed == content

    def request_dispatch(self, issue_number: int) -> bool:
        status, body = self._request(
            "POST",
            f"{self._issues}/{issue_number}/labels",
            {"labels": [self._dispatch_label]},
        )

        if status != 200:
            raise AssignmentUnavailable("Dispatch request unconfirmed")

        try:
            labels = [ForgejoLabel.model_validate(value) for value in json.loads(body)]
        except (ValidationError, ValueError, TypeError):
            raise AssignmentUnavailable("Dispatch response unreadable") from None

        return any(label.id == self._dispatch_label for label in labels)

    def dispatch_requested(self, issue_number: int) -> bool:
        status, body = self._request("GET", f"{self._issues}/{issue_number}")

        if status != 200:
            # A remote issue's absence or invisibility is not an absent local identity.
            raise AssignmentUnavailable("Issue observation unavailable")

        try:
            issue = ForgejoIssue.model_validate_json(body)
        except ValidationError:
            raise AssignmentUnavailable("Issue observation unreadable") from None

        if issue.number != issue_number:
            raise AssignmentUnavailable("Issue observation mismatched")

        return any(label.id == self._dispatch_label for label in issue.labels)
