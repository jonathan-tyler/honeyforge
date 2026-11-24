import assert from "node:assert/strict";
import { test } from "node:test";
import type {
  AttentionInboxComponent,
  AttentionInboxEntry,
} from "@honeyforge/attention-inbox-component";
import { AttentionInboxComponentApplication } from "#core/attention-inbox-component-application";
import { FakeAttentionInboxSource } from "#infrastructure/fake-attention-inbox-source";

await test("group importance orders tiers before numeric receipt and identity ties", () => {
  const inbox: AttentionInboxComponent = new AttentionInboxComponentApplication(
    new FakeAttentionInboxSource("initial"),
  );

  let items: readonly AttentionInboxEntry[] = [];

  inbox.items.observe((snapshot) => {
    items = snapshot;
  });

  assert.ok(items.every((item) => item.importance === "medium"));

  inbox.items.setGroupImportance("studio", "high");
  inbox.items.setGroupImportance("orchard-east", "low");

  assert.deepEqual(
    items.map(({ id }) => id),
    ["review-1", "action-1", "approval-1", "notice-1", "question-1"],
  );
  assert.deepEqual(
    items.map(({ importance }) => importance),
    ["high", "high", "medium", "medium", "low"],
  );
  assert.ok(items.every((item) => !item.seen && !item.actioned));

  inbox.items.setGroupImportance("studio", "medium");
  inbox.items.setGroupImportance("orchard-east", "medium");

  assert.deepEqual(
    items.map(({ id }) => id),
    ["question-1", "approval-1", "review-1", "action-1", "notice-1"],
  );
  inbox.dispose();
});

await test("whole-group settings survive arrivals independently of equal labels and markers", (context) => {
  context.mock.timers.enable({ apis: ["setTimeout"] });

  const inbox: AttentionInboxComponent = new AttentionInboxComponentApplication(
    new FakeAttentionInboxSource("importance"),
  );

  let items: readonly AttentionInboxEntry[] = [];

  inbox.items.observe((snapshot) => {
    items = snapshot;
  });

  assert.deepEqual(
    items.map(({ id }) => id),
    [
      "review-2",
      "question-1",
      "approval-1",
      "notice-2",
      "review-1",
      "action-1",
      "notice-1",
    ],
  );

  const original = items;

  inbox.items.visit("question-1");
  inbox.items.toggleActioned("review-1");
  inbox.items.setGroupImportance("orchard-west", "low");
  inbox.items.setGroupImportance("garden", "high");
  inbox.items.setGroupImportance("studio", "high");

  assert.deepEqual(
    items.map(({ id }) => id),
    [
      "review-2",
      "notice-2",
      "review-1",
      "action-1",
      "notice-1",
      "question-1",
      "approval-1",
    ],
  );
  assert.equal(
    items.find(({ id }) => id === "question-1")?.importance,
    "medium",
  );
  assert.equal(items.find(({ id }) => id === "approval-1")?.importance, "low");

  context.mock.timers.tick(10000);

  assert.deepEqual(
    items.map(({ id }) => id),
    [
      "arrival-2",
      "review-2",
      "notice-2",
      "review-1",
      "action-1",
      "notice-1",
      "question-1",
      "approval-1",
    ],
  );
  assert.deepEqual(
    items.map(({ importance, seen, actioned }) => [importance, seen, actioned]),
    [
      ["high", false, false],
      ["high", false, false],
      ["high", false, false],
      ["high", false, true],
      ["high", false, false],
      ["high", false, false],
      ["medium", true, false],
      ["low", false, false],
    ],
  );
  assert.ok(Object.isFrozen(items));
  assert.ok(
    items.every((item) => Object.isFrozen(item) && Object.isFrozen(item.group)),
  );
  assert.ok(
    original.every(
      (item) => item.importance === "medium" && !item.seen && !item.actioned,
    ),
  );

  const stop = inbox.items.observe((snapshot) => {
    assert.deepEqual(snapshot, items);
  });

  const unchanged = items;

  inbox.items.setGroupImportance("studio", "high");
  inbox.items.setGroupImportance("missing", "low");
  assert.equal(items, unchanged);
  stop();
  inbox.dispose();
  assert.throws(
    () => inbox.items.setGroupImportance("studio", "low"),
    /disposed/,
  );
});
