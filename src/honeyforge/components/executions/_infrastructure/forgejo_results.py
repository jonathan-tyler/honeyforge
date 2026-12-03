from pathlib import Path

import httpx
from pydantic import BaseModel, ValidationError

from .._core.attempt_records import ExecutionUnavailable
from .._core.execute import (
    CollectedPacket,
    PublishedPacket,
    PublishedSource,
)
from .._core.execution_contracts import ExecutionTarget
from .._core.retention import PacketExpiry
from .git_results import ForgejoGit
from .result_archive import ARCHIVE_LIMIT, decode_archive


class ForgejoCommit(BaseModel):
    sha: str


class ForgejoResults:
    def __init__(
        self,
        client: httpx.Client,
        origin: str,
        owner: str,
        token: str,
        git: ForgejoGit | None,
        storage: Path | None,
        *,
        exclusive_packet_namespace: bool = False,
    ) -> None:
        self._client = client
        self._origin = origin
        self._exclusive_packet_namespace = exclusive_packet_namespace
        self._packets = f"{origin}/api/packages/{owner}/generic/dispatch-result"
        self._headers = {
            "Authorization": f"token {token}",
            "Accept-Encoding": "identity",
        }
        self._git = git
        self._storage = storage

    def packet_location(self, attempt: ExecutionTarget) -> str:
        return f"{self._packets}/{attempt.assignment_id}/result.zip"

    def source_location(self, attempt: ExecutionTarget) -> str:
        return f"{self._origin}/{attempt.repository}"

    def publish_source(self, attempt: ExecutionTarget, head: str) -> None:
        if self._git is None or self._storage is None:
            raise ExecutionUnavailable("Source publication is not configured")

        self._git.publish(attempt, self._storage / attempt.assignment_id / "source.git", head)

    def publish_packet(self, attempt: ExecutionTarget, packet: CollectedPacket) -> None:
        try:
            with self._client.stream(
                "PUT",
                self.packet_location(attempt),
                content=packet.content,
                headers={**self._headers, "Content-Type": "application/zip"},
                follow_redirects=False,
                timeout=30,
            ) as response:
                if response.status_code != 201:
                    raise ExecutionUnavailable("Packet publication unconfirmed")
        except httpx.HTTPError:
            raise ExecutionUnavailable("Packet publication unconfirmed") from None

    def read_source(self, attempt: ExecutionTarget) -> PublishedSource | None:
        if self._git is None:
            raise ExecutionUnavailable("Source inspection is not configured")

        source = self._git.read(attempt)

        if source is not None:
            self._verify_commit(attempt.repository, source.head_commit)

        return source

    def _verify_commit(self, repository: str, commit: str) -> None:
        url = f"{self._origin}/api/v1/repos/{repository}/git/commits/{commit}"
        headers = {
            "Authorization": self._headers["Authorization"],
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        try:
            with self._client.stream(
                "GET", url, headers=headers, follow_redirects=False, timeout=10
            ) as response:
                if response.status_code != 200:
                    raise ExecutionUnavailable("Published Git commit is not readable")

                content = bytearray()

                for chunk in response.iter_bytes():
                    if len(content) + len(chunk) > 1024 * 1024:
                        raise ExecutionUnavailable("Forgejo response exceeds inspection bound")

                    content.extend(chunk)

                if ForgejoCommit.model_validate_json(bytes(content)).sha != commit:
                    raise ExecutionUnavailable("Published Git commit does not match the ref")
        except (httpx.HTTPError, ValidationError):
            raise ExecutionUnavailable("Published Git commit could not be verified") from None

    def read_packet(self, attempt: ExecutionTarget, digest: str) -> PublishedPacket | None:
        location = self.packet_location(attempt)

        try:
            with self._client.stream(
                "GET",
                location,
                headers=self._headers,
                follow_redirects=False,
                timeout=10,
            ) as response:
                if response.status_code == 404:
                    return None

                if (
                    response.status_code != 200
                    or response.headers.get("Content-Encoding", "identity") != "identity"
                ):
                    raise ExecutionUnavailable("Packet observation unavailable")

                content = bytearray()

                for chunk in response.iter_bytes(chunk_size=65536):
                    if len(content) + len(chunk) > ARCHIVE_LIMIT:
                        raise ExecutionUnavailable("Published packet exceeds transport bound")

                    content.extend(chunk)
        except httpx.HTTPError:
            raise ExecutionUnavailable("Packet observation unavailable") from None

        return decode_archive(bytes(content), digest, location, attempt)

    def expire_packet(self, inputs: ExecutionTarget, digest: str) -> PacketExpiry:
        try:
            packet = self.read_packet(inputs, digest)

            if packet is None:
                return "absent"

            if not self._exclusive_packet_namespace:
                return "withheld"

            # Generic Package DELETE has no compare-and-delete precondition. Only the
            # serialized trusted writer may change this namespace, including between
            # the digest/receipt check and the exact file DELETE.
            with self._client.stream(
                "DELETE",
                self.packet_location(inputs),
                headers=self._headers,
                follow_redirects=False,
                timeout=10,
            ) as response:
                if response.status_code != 204:
                    return "withheld"

            return "expired" if self.read_packet(inputs, digest) is None else "withheld"
        except (httpx.HTTPError, ExecutionUnavailable):
            return "withheld"
