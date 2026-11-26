import json

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .._core.assignment_records import AssignmentRecord, DispatchUnavailable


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
        self._dispatch_label = dispatch_label

    def _request(
        self, method: str, path: str, body: object | None = None
    ) -> tuple[int, bytes]:
        try:
            # No redirects, transport retries or response-driven write retries.
            with self._client.stream(
                method,
                f"{self._base_url}/api/v1/{path}",
                headers=self._headers,
                content=None if body is None else json.dumps(body).encode(),
                extensions={},
                follow_redirects=False,
                timeout=10,
            ) as response:
                chunks: list[bytes] = []
                size = 0

                for chunk in response.iter_bytes():
                    size += len(chunk)

                    if size > 1024 * 1024:
                        raise DispatchUnavailable(
                            "Forgejo response exceeds intake bound"
                        )

                    chunks.append(chunk)

                return response.status_code, b"".join(chunks)
        except httpx.HTTPError:
            raise DispatchUnavailable("Forgejo response unconfirmed") from None

    def source_exists(self, repository: str, commit: str) -> bool:
        status, body = self._request("GET", f"repos/{repository}/git/commits/{commit}")

        if status == 404:
            return False

        if status != 200:
            raise DispatchUnavailable("Source unavailable")

        try:
            return ForgejoCommit.model_validate_json(body).sha == commit
        except ValidationError:
            raise DispatchUnavailable("Source response unreadable") from None

    def create_issue(self, record: AssignmentRecord) -> int:
        payload = {
            "title": f"Dispatch {record.assignment_id}",
            "body": record.submission.model_dump_json(),
        }

        status, body = self._request("POST", self._issues, payload)

        if status != 201:
            raise DispatchUnavailable("Issue creation unconfirmed")

        try:
            return ForgejoCreatedIssue.model_validate_json(body).number
        except ValidationError:
            raise DispatchUnavailable("Issue creation response unreadable") from None

    def request_dispatch(self, issue_number: int) -> bool:
        status, body = self._request(
            "POST",
            f"{self._issues}/{issue_number}/labels",
            {"labels": [self._dispatch_label]},
        )

        if status != 200:
            raise DispatchUnavailable("Dispatch request unconfirmed")

        try:
            labels = [ForgejoLabel.model_validate(value) for value in json.loads(body)]
        except (ValidationError, ValueError, TypeError):
            raise DispatchUnavailable("Dispatch response unreadable") from None

        return any(label.id == self._dispatch_label for label in labels)

    def dispatch_requested(self, issue_number: int) -> bool:
        status, body = self._request("GET", f"{self._issues}/{issue_number}")

        if status != 200:
            # A remote issue's absence or invisibility is not an absent local identity.
            raise DispatchUnavailable("Issue observation unavailable")

        try:
            issue = ForgejoIssue.model_validate_json(body)
        except ValidationError:
            raise DispatchUnavailable("Issue observation unreadable") from None

        if issue.number != issue_number:
            raise DispatchUnavailable("Issue observation mismatched")

        return any(label.id == self._dispatch_label for label in issue.labels)
