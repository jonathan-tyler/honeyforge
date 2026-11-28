from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from attention_inbox.components.attention_inbox import AttentionInboxComponent, AttentionInboxError


def test_explicit_triage_preserves_all_other_state(
    attention_inbox: AttentionInboxComponent,
) -> None:
    receipt = attention_inbox.publish(
        {
            "group_key": "équipe/雪",
            "group_label": "  First  ",
            "kind": "approval",
            "description": "  Synthetic café\n",
            "source_label": "",
            "context_path": "../inert",
        }
    )

    original = attention_inbox.get_entry(receipt.item_id)

    assert original is not None

    for _ in range(2):
        assert attention_inbox.set_seen(receipt.item_id, True) == replace(original, seen=True)

    for value in [True, True, False, False]:
        assert attention_inbox.set_actioned(receipt.item_id, value) == replace(
            original, seen=True, actioned=value
        )

    group = attention_inbox.snapshot().groups[0]

    for value in ["high", "high", "low", "medium"]:
        updated = attention_inbox.set_importance(group.group_key, value)

        assert updated.group_label == group.group_label
        assert updated.group_key == group.group_key
        assert updated.importance == value

    assert attention_inbox.get_entry(receipt.item_id) == replace(original, seen=True)


@pytest.mark.parametrize("value", [False, None, 1, "true", [], {}])
def test_seen_rejects_anything_but_true_without_mutation(
    attention_inbox: AttentionInboxComponent, value: object
) -> None:
    receipt = attention_inbox.publish(
        {"group_key": "key", "group_label": "Label", "kind": "notice", "description": "Text"}
    )

    before = attention_inbox.snapshot()

    with pytest.raises(AttentionInboxError, match="^invalid_input$"):
        attention_inbox.set_seen(receipt.item_id, value)

    assert attention_inbox.snapshot() == before


def test_overlapping_publication_and_triage_never_lose_fields(
    attention_inbox: AttentionInboxComponent,
) -> None:
    values = {"group_key": "key", "group_label": "First", "kind": "notice", "description": "Text"}
    first = attention_inbox.publish(values)

    def exercise(index: int) -> str:
        receipt = attention_inbox.publish(values | {"group_label": "Later"})

        attention_inbox.set_seen(first.item_id, True)
        attention_inbox.set_actioned(first.item_id, True)
        attention_inbox.set_importance("key", "high")
        snapshot = attention_inbox.snapshot()

        assert len(snapshot.groups) == 1
        assert all(item.group_key == "key" for item in snapshot.items)
        return receipt.item_id

    with ThreadPoolExecutor(max_workers=8) as pool:
        identities = set(pool.map(exercise, range(30))) | {first.item_id}

    snapshot = attention_inbox.snapshot()

    assert {item.item_id for item in snapshot.items} == identities
    assert len(identities) == 31
    assert all(
        not entry.seen and not entry.actioned
        for entry in snapshot.items
        if entry.item_id != first.item_id
    )
    entry = attention_inbox.get_entry(first.item_id)

    assert entry is not None and entry.seen and entry.actioned
    assert snapshot.groups[0].group_label == "First"
    assert snapshot.groups[0].importance == "high"
