from pathlib import Path

import pytest

from attention_inbox.components.attention_inbox import AttentionInboxComponent
from attention_inbox.components.attention_inbox.attention_inbox_component_factories import (
    create_sqlite_attention_inbox_component,
)


@pytest.fixture
def attention_inbox(tmp_path: Path) -> AttentionInboxComponent:
    return create_sqlite_attention_inbox_component(tmp_path / "attention.sqlite")
