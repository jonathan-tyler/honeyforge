from collections.abc import Mapping
from typing import Protocol

from ._core.publication import (
    AttentionGroup,
    AttentionInboxEntry,
    AttentionPublicationReceipt,
    AttentionSnapshot,
)


class AttentionInboxComponent(Protocol):
    def publish(self, values: Mapping[str, object]) -> AttentionPublicationReceipt: ...

    def snapshot(self) -> AttentionSnapshot: ...

    def get_entry(self, item_id: str) -> AttentionInboxEntry | None: ...

    def set_seen(self, item_id: str, seen: object) -> AttentionInboxEntry: ...

    def set_actioned(self, item_id: str, actioned: object) -> AttentionInboxEntry: ...

    def set_importance(self, group_key: object, importance: object) -> AttentionGroup: ...
