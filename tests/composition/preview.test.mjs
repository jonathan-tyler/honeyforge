import assert from "node:assert/strict";
import { test } from "node:test";
import { createPreview } from "../../dist/composition.js";

test("preview composition selects reset fake initial and empty observations", () => {
  for (const [args, expected] of [
    [[], 5],
    [["--scenario", "empty"], 0],
    [[], 5],
  ]) {
    const preview = createPreview(args);
    let observed;
    const unsubscribe = preview.attentionInbox.items.observe((items) => {
      observed = items;
    });

    assert.equal(observed.length, expected);
    assert.match(preview.label, /FAKE.*reset on launch/);
    unsubscribe();
    preview.attentionInbox.dispose();
  }
});

test("unknown preview controls fail before starting a terminal", () => {
  assert.throws(() => createPreview(["--scenario", "unknown"]), /Usage:/);
  assert.throws(() => createPreview(["--other"]), /Usage:/);
});

test("fresh previews reset importance and markers while same-session observations retain them", () => {
  for (let launch = 0; launch < 2; launch += 1) {
    const preview = createPreview([]);
    let observed;
    const stop = preview.attentionInbox.items.observe((items) => {
      observed = items;
    });

    assert.ok(observed.every((item) => !item.seen && !item.actioned));
    assert.ok(observed.every((item) => item.importance === "medium"));
    preview.attentionInbox.items.visit("question-1");
    preview.attentionInbox.items.toggleActioned("approval-1");
    assert.equal(observed[0].seen, true);
    assert.equal(observed[0].actioned, false);
    assert.equal(observed[1].seen, false);
    assert.equal(observed[1].actioned, true);

    preview.attentionInbox.items.setGroupImportance("studio", "high");
    preview.attentionInbox.items.setGroupImportance("orchard-east", "low");
    assert.deepEqual(
      observed.map(({ id }) => id),
      ["review-1", "action-1", "approval-1", "notice-1", "question-1"],
    );
    assert.equal(observed[2].actioned, true);
    assert.equal(observed[4].seen, true);
    stop();
    preview.attentionInbox.dispose();
  }
});

test("importance preview routes varied receipts and arrivals through real component policy", (context) => {
  context.mock.timers.enable({ apis: ["setTimeout"] });

  const preview = createPreview(["--scenario", "importance"]);
  let observed;

  preview.attentionInbox.items.observe((items) => {
    observed = items;
  });

  assert.deepEqual(
    observed.map(({ id }) => id),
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

  preview.attentionInbox.items.setGroupImportance("studio", "low");
  preview.attentionInbox.items.setGroupImportance("garden", "high");
  context.mock.timers.tick(10000);

  assert.deepEqual(
    observed.map(({ id }) => id),
    [
      "notice-2",
      "notice-1",
      "question-1",
      "approval-1",
      "arrival-2",
      "review-2",
      "review-1",
      "action-1",
    ],
  );
  assert.equal(observed[4].importance, "low");
  assert.ok(observed.every((item) => !item.seen && !item.actioned));
  preview.attentionInbox.dispose();
});
