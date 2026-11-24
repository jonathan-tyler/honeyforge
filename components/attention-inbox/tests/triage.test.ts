import assert from "node:assert/strict";
import { test } from "node:test";
import type {
  AttentionInboxComponent,
  AttentionInboxEntry,
} from "@honeyforge/attention-inbox-component";
import { AttentionInboxComponentApplication } from "#core/attention-inbox-component-application";
import { FakeAttentionInboxSource } from "#infrastructure/fake-attention-inbox-source";

await test("deliberate visits and reversible actioned bookkeeping are independent", () => {
  const inbox: AttentionInboxComponent = new AttentionInboxComponentApplication(
    new FakeAttentionInboxSource("initial"),
  );

  const snapshots: { id: string; seen: boolean; actioned: boolean }[][] = [];
  const unsubscribe = inbox.items.observe((items) => {
    snapshots.push(
      items.map(({ id, seen, actioned }) => ({ id, seen, actioned })),
    );
  });

  assert.deepEqual(
    snapshots[0].map(({ seen, actioned }) => [seen, actioned]),
    [
      [false, false],
      [false, false],
      [false, false],
      [false, false],
      [false, false],
    ],
  );

  inbox.items.visit("approval-1");
  inbox.items.toggleActioned("question-1");
  assert.deepEqual(snapshots.at(-1)?.slice(0, 2), [
    { id: "question-1", seen: false, actioned: true },
    { id: "approval-1", seen: true, actioned: false },
  ]);

  inbox.items.toggleActioned("question-1");
  assert.deepEqual(snapshots.at(-1)?.slice(0, 2), [
    { id: "question-1", seen: false, actioned: false },
    { id: "approval-1", seen: true, actioned: false },
  ]);
  assert.equal(snapshots.at(-1)?.length, 5);
  assert.equal(snapshots[0][1].seen, false);

  unsubscribe();
  inbox.dispose();
});

await test("arrival and new observers preserve markers without visiting untouched items", (context) => {
  context.mock.timers.enable({ apis: ["setTimeout"] });

  const inbox: AttentionInboxComponent = new AttentionInboxComponentApplication(
    new FakeAttentionInboxSource("live"),
  );

  let items: readonly AttentionInboxEntry[] = [];
  const unsubscribe = inbox.items.observe((snapshot) => {
    items = snapshot;
  });

  inbox.items.visit("question-1");
  inbox.items.toggleActioned("approval-1");

  const beforeArrival = items;

  context.mock.timers.tick(3000);
  assert.equal(items.length, 6);
  assert.deepEqual(
    items.map(({ seen, actioned }) => [seen, actioned]),
    [
      [true, false],
      [false, true],
      [false, false],
      [false, false],
      [false, false],
      [false, false],
    ],
  );
  assert.equal(beforeArrival.length, 5);
  assert.ok(Object.isFrozen(items));
  assert.ok(Object.isFrozen(items[0]));

  const stop = inbox.items.observe((snapshot) => {
    assert.deepEqual(snapshot, items);
  });

  stop();
  unsubscribe();
  inbox.items.toggleActioned("approval-1");
  inbox.items.visit("missing");
  inbox.items.toggleActioned("missing");
  assert.equal(items[1].actioned, true);
  inbox.dispose();
  assert.throws(() => inbox.items.visit("question-1"), /disposed/);
  assert.throws(() => inbox.items.toggleActioned("question-1"), /disposed/);
});
