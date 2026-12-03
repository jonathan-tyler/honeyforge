from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Self


class ConfigurationError(Exception):
    pass


@dataclass(frozen=True)
class AttentionSettings:
    db_path: Path
    publish_token: str
    triage_token: str
    allowed_hosts: tuple[str, ...]

    @classmethod
    def from_environment(cls, values: Mapping[str, str]) -> Self:
        path = values.get("ATTENTION_DB_PATH", "")
        publish = values.get("ATTENTION_PUBLISH_TOKEN", "")
        triage = values.get("ATTENTION_TRIAGE_TOKEN", "")
        hosts = tuple(
            values.get("ATTENTION_ALLOWED_HOSTS", "127.0.0.1:8080,localhost:8080,[::1]:8080").split(
                ","
            )
        )

        if (
            not path
            or "\x00" in path
            or not Path(path).is_absolute()
            or publish == triage
            or not all(
                token and all(33 <= ord(c) <= 126 for c in token) for token in (publish, triage)
            )
            or not hosts
            or any(
                not host or not host.isascii() or any(c in host for c in "/@* \t\r\n")
                for host in hosts
            )
        ):
            raise ConfigurationError("invalid_configuration")

        return cls(Path(path), publish, triage, hosts)
