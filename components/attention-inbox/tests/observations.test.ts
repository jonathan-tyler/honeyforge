import assert from "node:assert/strict";
import { test } from "node:test";
import type {
  AttentionInboxComponent,
  AttentionInboxItem,
} from "@honeyforge/attention-inbox-component";
import { AttentionInboxComponentApplication } from "#core/attention-inbox-component-application";
import { FakeAttentionInboxSource } from "#infrastructure/fake-attention-inbox-source";

await test("observations are oldest receipt first with deterministic identity ties", () => {
  const attentionInbox: AttentionInboxComponent =
    new AttentionInboxComponentApplication(
      new FakeAttentionInboxSource("initial"),
    );

  let items: readonly AttentionInboxItem[] = [];
  const unsubscribe = attentionInbox.items.observe((snapshot) => {
    items = snapshot;
  });

  assert.deepEqual(
    items.map((item) => item.id),
    ["question-1", "approval-1", "review-1", "action-1", "notice-1"],
  );
  assert.deepEqual(
    items.map((item) => item.kind),
    ["question", "approval", "review", "action", "notice"],
  );
  assert.equal(items[0].group.label, items[1].group.label);
  assert.notEqual(items[0].group.id, items[1].group.id);
  assert.equal(items[1].source, undefined);
  assert.equal(items[1].context, undefined);
  assert.ok(items[0].source?.startsWith("synthetic publisher / "));
  assert.ok(items[0].source?.endsWith("SOURCE-END"));
  assert.ok(items[0].context?.endsWith("CONTEXT-END"));

  unsubscribe();
  attentionInbox.dispose();
});

await test("empty observations and fresh construction have no retained preview state", () => {
  for (const [scenario, expected] of [
    ["empty", 0],
    ["initial", 5],
    ["empty", 0],
  ] as const) {
    const attentionInbox: AttentionInboxComponent =
      new AttentionInboxComponentApplication(
        new FakeAttentionInboxSource(scenario),
      );

    let observed = -1;
    const unsubscribe = attentionInbox.items.observe((items) => {
      observed = items.length;
    });

    assert.equal(observed, expected);
    unsubscribe();
    attentionInbox.dispose();
  }
});

await test("live observations add a complete late item, unsubscribe and disposal end delivery", (context) => {
  context.mock.timers.enable({ apis: ["setTimeout"] });

  const attentionInbox: AttentionInboxComponent =
    new AttentionInboxComponentApplication(
      new FakeAttentionInboxSource("live"),
    );

  const snapshots: (readonly AttentionInboxItem[])[] = [];
  const unsubscribe = attentionInbox.items.observe((items) => {
    snapshots.push(items);
  });

  context.mock.timers.tick(2999);
  assert.equal(snapshots.length, 1);
  context.mock.timers.tick(1);
  assert.deepEqual(
    snapshots[1].map((item) => item.id),
    [
      "question-1",
      "approval-1",
      "review-1",
      "action-1",
      "notice-1",
      "arrival-1",
    ],
  );
  assert.equal(snapshots[1][5].source, "fake live feed");
  assert.equal(snapshots[0].length, 5);
  assert.ok(Object.isFrozen(snapshots[0][0].group));

  unsubscribe();
  attentionInbox.dispose();
  assert.throws(() => attentionInbox.items.observe(() => {}), /disposed/);
});

await test("unsubscribing or disposing before arrival prevents later observations", (context) => {
  context.mock.timers.enable({ apis: ["setTimeout"] });

  for (const dispose of [false, true]) {
    const attentionInbox: AttentionInboxComponent =
      new AttentionInboxComponentApplication(
        new FakeAttentionInboxSource("live"),
      );

    const snapshots: (readonly AttentionInboxItem[])[] = [];
    const unsubscribe = attentionInbox.items.observe((items) => {
      snapshots.push(items);
    });

    if (dispose) {
      attentionInbox.dispose();
    } else {
      unsubscribe();
    }

    context.mock.timers.tick(3000);
    assert.equal(snapshots.length, 1);
    attentionInbox.dispose();
  }
});
