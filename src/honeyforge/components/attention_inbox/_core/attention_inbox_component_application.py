from collections.abc import Mapping

from .publication import (
    AttentionGroup,
    AttentionInboxEntry,
    AttentionInboxError,
    AttentionPublicationReceipt,
    AttentionPublicationStore,
    AttentionSnapshot,
    validate_publication,
)


class AttentionInboxComponentApplication:
    def __init__(self, store: AttentionPublicationStore) -> None:
        self._store = store

    def publish(self, values: Mapping[str, object]) -> AttentionPublicationReceipt:
        return self._store.save(validate_publication(values))

    def snapshot(self) -> AttentionSnapshot:
        return self._store.snapshot()

    def get_entry(self, item_id: str) -> AttentionInboxEntry | None:
        return self._store.get_entry(item_id)

    def set_seen(self, item_id: str, seen: object) -> AttentionInboxEntry:
        if seen is not True:
            raise AttentionInboxError("invalid_input")

        return self._store.set_marker(item_id, "seen", True)

    def set_actioned(self, item_id: str, actioned: object) -> AttentionInboxEntry:
        if not isinstance(actioned, bool):
            raise AttentionInboxError("invalid_input")

        return self._store.set_marker(item_id, "actioned", actioned)

    def set_importance(self, group_key: object, importance: object) -> AttentionGroup:
        if not isinstance(group_key, str) or importance not in ("high", "medium", "low"):
            raise AttentionInboxError("invalid_input")

        try:
            valid_key = bool(group_key.strip()) and len(group_key.encode("utf-8")) <= 256
        except UnicodeError:
            valid_key = False

        if not valid_key:
            raise AttentionInboxError("invalid_input")

        return self._store.set_importance(group_key, importance)
