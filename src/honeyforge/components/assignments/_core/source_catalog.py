import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass

from .assignment_contracts import DispatchOptions, ExecutionOption, SourceOption


@dataclass(frozen=True)
class PermittedSource:
    source_id: str
    description: str
    repository: str


class SourceCatalog:
    def __init__(
        self,
        sources: tuple[PermittedSource, ...],
        worker_description: str,
        host_vm: str,
        local_dev_container_id: str | None,
    ) -> None:
        self.sources = {source.source_id: source for source in sources}
        self._options = [
            SourceOption(source_id=source.source_id, description=source.description)
            for source in sorted(sources, key=lambda source: source.source_id)
        ]

        self._host_vm = host_vm
        self._executions = {host_vm: ExecutionOption(execution_id=host_vm, kind="host-vm")}

        if local_dev_container_id is not None:
            self._executions[local_dev_container_id] = ExecutionOption(
                execution_id=local_dev_container_id, kind="local-podman-dev-container"
            )

        self._worker_description = worker_description
        self._key = secrets.token_bytes(32)
        self._snapshot = hashlib.sha256(
            json.dumps([option.model_dump() for option in self._options], sort_keys=True).encode()
        ).hexdigest()

    def execution(self, execution_id: str | None) -> ExecutionOption | None:
        return self._executions.get(self._host_vm if execution_id is None else execution_id)

    def page(self, cursor: str | None) -> DispatchOptions:
        offset = 0
        expires = int(time.time()) + 900

        if cursor is not None:
            try:
                payload, signature = cursor.split(".")
                expected = hmac.new(self._key, payload.encode(), "sha256").hexdigest()

                if not hmac.compare_digest(expected, signature):
                    raise ValueError

                raw = base64.urlsafe_b64decode(payload).decode()
                snapshot, offset_text, expires_text = raw.split(":")
                offset, expires = int(offset_text), int(expires_text)

                if (
                    snapshot != self._snapshot
                    or expires <= time.time()
                    or offset <= 0
                    or offset >= len(self._options)
                    or offset % 50 != 0
                ):
                    raise ValueError
            except (ValueError, UnicodeError):
                raise ValueError("Invalid or expired source cursor") from None

        next_cursor = None

        if offset + 50 < len(self._options):
            payload = base64.urlsafe_b64encode(
                f"{self._snapshot}:{offset + 50}:{expires}".encode()
            ).decode()

            signature = hmac.new(self._key, payload.encode(), "sha256").hexdigest()
            next_cursor = f"{payload}.{signature}"

        return DispatchOptions(
            sources=self._options[offset : offset + 50],
            worker_description=self._worker_description,
            executions=list(self._executions.values()),
            default_execution_id=self._host_vm,
            next_cursor=next_cursor,
        )
