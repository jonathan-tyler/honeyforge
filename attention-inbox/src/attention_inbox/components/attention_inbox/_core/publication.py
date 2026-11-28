import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Literal, Protocol, cast

AttentionKind = Literal["question", "approval", "review", "action", "notice"]
AttentionImportance = Literal["high", "medium", "low"]
KINDS = ("question", "approval", "review", "action", "notice")


class AttentionInboxError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class AttentionPublication:
    group_key: str
    group_label: str
    kind: AttentionKind
    description: str
    source_label: str | None
    context_path: str | None


@dataclass(frozen=True)
class AttentionPublicationReceipt:
    item_id: str
    received_at: str


@dataclass(frozen=True)
class AttentionInboxEntry:
    item_id: str
    group_key: str
    kind: AttentionKind
    description: str
    source_label: str | None
    context_path: str | None
    received_at: str
    seen: bool = False
    actioned: bool = False


@dataclass(frozen=True)
class AttentionGroup:
    group_key: str
    group_label: str
    importance: AttentionImportance = "medium"


@dataclass(frozen=True)
class AttentionSnapshot:
    # Keep the established wire collection name when serialized by the server.
    items: tuple[AttentionInboxEntry, ...]
    groups: tuple[AttentionGroup, ...]


class AttentionPublicationStore(Protocol):
    def save(self, publication: AttentionPublication) -> AttentionPublicationReceipt: ...

    def snapshot(self) -> AttentionSnapshot: ...

    def get_entry(self, item_id: str) -> AttentionInboxEntry | None: ...

    def set_marker(
        self, item_id: str, marker: Literal["seen", "actioned"], value: bool
    ) -> AttentionInboxEntry: ...

    def set_importance(self, group_key: str, importance: AttentionImportance) -> AttentionGroup: ...


def validate_publication(values: Mapping[str, object]) -> AttentionPublication:
    required = {"group_key": 256, "group_label": 1024, "description": 48 * 1024}
    optional = {"source_label": 1024, "context_path": 4096}
    allowed = required.keys() | optional.keys() | {"kind"}

    if values.keys() - allowed or values.get("kind") not in KINDS:
        raise AttentionInboxError("invalid_input")

    strings: dict[str, str | None] = {}

    for field, limit in (required | optional).items():
        value = values.get(field)

        if value is None and field in optional:
            strings[field] = None
            continue

        if not isinstance(value, str) or (field in required and not value.strip()):
            raise AttentionInboxError("invalid_input")

        try:
            size = len(value.encode("utf-8"))
        except UnicodeError:
            raise AttentionInboxError("invalid_input") from None

        if size > limit:
            raise AttentionInboxError("invalid_input")

        strings[field] = value

    # Validation above establishes required strings and the closed kind set.
    publication = AttentionPublication(
        group_key=cast(str, strings["group_key"]),
        group_label=cast(str, strings["group_label"]),
        kind=cast(AttentionKind, values["kind"]),
        description=cast(str, strings["description"]),
        source_label=strings["source_label"],
        context_path=strings["context_path"],
    )

    encoded = json.dumps(
        asdict(publication), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")

    if len(encoded) > 64 * 1024:
        raise AttentionInboxError("invalid_input")

    return publication
