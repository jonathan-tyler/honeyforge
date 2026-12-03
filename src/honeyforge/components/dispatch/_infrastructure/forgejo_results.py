from pathlib import Path

import httpx

from .._core.assignment_execution import (
    AttemptInput,
    CollectedPacket,
    PublishedPacket,
    PublishedSource,
)
from .._core.assignment_records import DispatchUnavailable
from .._core.assignment_retention import PacketExpiry
from .forgejo_assignment_gateway import ForgejoAssignmentGateway
from .git_results import ForgejoGit
from .result_archive import ARCHIVE_LIMIT, decode_archive


class ForgejoResults:
    def __init__(
        self,
        client: httpx.Client,
        origin: str,
        owner: str,
        token: str,
        gateway: ForgejoAssignmentGateway,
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
        self._gateway = gateway
        self._storage = storage

    def packet_location(self, attempt: AttemptInput) -> str:
        return f"{self._packets}/{attempt.assignment_id}/result.zip"

    def source_location(self, attempt: AttemptInput) -> str:
        return f"{self._origin}/{attempt.repository}"

    def publish_source(self, attempt: AttemptInput, head: str) -> None:
        if self._git is None or self._storage is None:
            raise DispatchUnavailable("Source publication is not configured")

        self._git.publish(attempt, self._storage / attempt.assignment_id / "source.git", head)

    def publish_packet(self, attempt: AttemptInput, packet: CollectedPacket) -> None:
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
                    raise DispatchUnavailable("Packet publication unconfirmed")
        except httpx.HTTPError:
            raise DispatchUnavailable("Packet publication unconfirmed") from None

    def read_source(self, attempt: AttemptInput) -> PublishedSource | None:
        if self._git is None:
            raise DispatchUnavailable("Source inspection is not configured")

        source = self._git.read(attempt)

        if source is not None and not self._gateway.source_exists(
            attempt.repository, source.head_commit
        ):
            raise DispatchUnavailable("Published Git commit is not readable")

        return source

    def read_packet(self, attempt: AttemptInput, digest: str) -> PublishedPacket | None:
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
                    raise DispatchUnavailable("Packet observation unavailable")

                content = bytearray()

                for chunk in response.iter_bytes(chunk_size=65536):
                    if len(content) + len(chunk) > ARCHIVE_LIMIT:
                        raise DispatchUnavailable("Published packet exceeds transport bound")

                    content.extend(chunk)
        except httpx.HTTPError:
            raise DispatchUnavailable("Packet observation unavailable") from None

        return decode_archive(bytes(content), digest, location, attempt)

    def expire_packet(self, inputs: AttemptInput, digest: str) -> PacketExpiry:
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
        except (httpx.HTTPError, DispatchUnavailable):
            return "withheld"
