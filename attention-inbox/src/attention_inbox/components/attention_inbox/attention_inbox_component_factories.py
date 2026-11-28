from pathlib import Path

from ._core.attention_inbox_component_application import AttentionInboxComponentApplication
from ._core.publication import AttentionInboxError
from ._infrastructure.sqlite_attention_store import SqliteAttentionStore
from .attention_inbox_component import AttentionInboxComponent


def create_sqlite_attention_inbox_component(path: Path) -> AttentionInboxComponent:
    if not path.is_absolute() or str(path) == ":memory:":
        raise AttentionInboxError("invalid_configuration")

    return AttentionInboxComponentApplication(SqliteAttentionStore(path))
