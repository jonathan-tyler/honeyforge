from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Self
from urllib.parse import urlsplit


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


@dataclass(frozen=True)
class KnowledgeBaseWriteSettings:
    writer_token: str = field(repr=False)
    control_token: str = field(repr=False)


@dataclass(frozen=True)
class KnowledgeBaseSettings:
    space_url: str = field(repr=False)
    reader_token: str = field(repr=False)
    control_token: str = field(repr=False)
    write: KnowledgeBaseWriteSettings | None = None

    @classmethod
    def from_environment(
        cls, values: Mapping[str, str], attention: AttentionSettings
    ) -> Self | None:
        keys = (
            "KNOWLEDGE_BASE_SPACE_URL",
            "KNOWLEDGE_BASE_READER_TOKEN",
            "KNOWLEDGE_BASE_CONTROL_TOKEN",
        )

        write_keys = ("KNOWLEDGE_BASE_WRITER_TOKEN", "KNOWLEDGE_BASE_WRITE_CONTROL_TOKEN")

        if not any(key in values for key in (*keys, *write_keys)):
            return None

        url, reader, control = (values.get(key, "") for key in keys)

        try:
            parsed = urlsplit(url)
            port = parsed.port
        except ValueError:
            raise ConfigurationError("invalid_configuration") from None

        grants = (reader, control, attention.publish_token, attention.triage_token)
        write = None

        if any(key in values for key in write_keys):
            writer, write_control = (values.get(key, "") for key in write_keys)
            write = KnowledgeBaseWriteSettings(writer, write_control)
            grants += (writer, write_control)

        if (
            not url.isascii()
            or any(ord(char) <= 32 or ord(char) == 127 for char in url)
            or any(char in url for char in "\\?#")
            or parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or port == 0
            or any(part in {".", ".."} for part in parsed.path.split("/"))
            or not all(token and all(33 <= ord(char) <= 126 for char in token) for token in grants)
            or len(set(grants)) != len(grants)
        ):
            raise ConfigurationError("invalid_configuration")

        return cls(url, reader, control, write)
