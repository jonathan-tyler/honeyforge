from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pytest

from attention_inbox.components.attention_inbox import AttentionInboxComponent, AttentionInboxError


def publication(**overrides: object) -> dict[str, object]:
    return {
        "group_key": "project/été",
        "group_label": "  Équipe  ",
        "kind": "question",
        "description": "  Should we proceed?\n",
    } | overrides


def test_receipt_full_entry_and_first_group_label(attention_inbox: AttentionInboxComponent) -> None:
    receipt = attention_inbox.publish(publication(context_path="../../inert", source_label=""))
    repeated = attention_inbox.publish(publication(group_label="Replacement"))
    other = attention_inbox.publish(publication(group_key="other"))
    snapshot = attention_inbox.snapshot()

    assert len({receipt.item_id, repeated.item_id, other.item_id}) == 3
    offset = datetime.fromisoformat(receipt.received_at).utcoffset()

    assert offset is not None and offset.total_seconds() == 0
    assert snapshot.items == tuple(sorted(snapshot.items, key=lambda i: (i.received_at, i.item_id)))
    assert [g.group_key for g in snapshot.groups] == ["other", "project/été"]
    assert [g.group_label for g in snapshot.groups] == ["  Équipe  ", "  Équipe  "]
    assert all(g.importance == "medium" for g in snapshot.groups)
    entry = attention_inbox.get_entry(receipt.item_id)

    assert entry is not None
    assert (entry.description, entry.context_path, entry.source_label) == (
        "  Should we proceed?\n",
        "../../inert",
        "",
    )
    assert entry.received_at == receipt.received_at
    assert not entry.seen and not entry.actioned
    repeated_entry = attention_inbox.get_entry(repeated.item_id)

    assert repeated_entry is not None and repeated_entry.source_label is None
    assert attention_inbox.get_entry("absent") is None
    assert attention_inbox.snapshot() == snapshot


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("group_key", ""),
        ("group_label", "\t \n"),
        ("description", "\u2003"),
        ("group_key", None),
        ("group_label", 42),
        ("description", ["text"]),
        ("kind", "invalid"),
        ("kind", True),
        ("kind", ["notice"]),
        ("source_label", False),
        ("context_path", {}),
        ("extra", "secret"),
        ("group_key", "é" * 129),
        ("group_label", "a" * 1025),
        ("description", "a" * (48 * 1024 + 1)),
        ("source_label", "a" * 1025),
        ("context_path", "a" * 4097),
        ("description", "\x00" * 11000),
        ("description", "\ud800"),
    ],
)
def test_invalid_publication_has_no_partial_state(
    attention_inbox: AttentionInboxComponent, field: str, value: object
) -> None:
    with pytest.raises(AttentionInboxError, match="^invalid_input$"):
        attention_inbox.publish(publication(**{field: value}))

    assert attention_inbox.snapshot().items == ()
    assert attention_inbox.snapshot().groups == ()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("group_key", "é" * 128),
        ("group_label", "a" * 1024),
        ("description", "a" * (48 * 1024)),
        ("source_label", "a" * 1024),
        ("context_path", "a" * 4096),
        ("description", "\x00" * 10000),
        ("source_label", ""),
        ("context_path", ""),
        ("kind", "approval"),
        ("kind", "review"),
        ("kind", "action"),
        ("kind", "notice"),
    ],
)
def test_accepted_limits_and_kinds(
    attention_inbox: AttentionInboxComponent, field: str, value: object
) -> None:
    receipt = attention_inbox.publish(publication(**{field: value}))

    assert attention_inbox.get_entry(receipt.item_id) is not None


def test_concurrent_calls_are_distinct_and_snapshots_consistent(
    attention_inbox: AttentionInboxComponent,
) -> None:
    first = attention_inbox.publish(publication())

    def publish(index: int) -> str:
        receipt = attention_inbox.publish(publication(group_label=f"later-{index}"))
        snapshot = attention_inbox.snapshot()

        assert {g.group_key for g in snapshot.groups} == {i.group_key for i in snapshot.items}
        return receipt.item_id

    with ThreadPoolExecutor(max_workers=8) as pool:
        identities = set(pool.map(publish, range(40)))

    assert len(identities | {first.item_id}) == 41
    assert len(attention_inbox.snapshot().items) == 41
    assert attention_inbox.snapshot().groups[0].group_label == "  Équipe  "
