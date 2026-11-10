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

test("fresh previews reset both markers while same-session observations retain them", () => {
  for (let launch = 0; launch < 2; launch += 1) {
    const preview = createPreview([]);
    let observed;
    const stop = preview.attentionInbox.items.observe((items) => {
      observed = items;
    });

    assert.ok(observed.every((item) => !item.seen && !item.actioned));
    preview.attentionInbox.items.visit("question-1");
    preview.attentionInbox.items.toggleActioned("approval-1");
    assert.equal(observed[0].seen, true);
    assert.equal(observed[0].actioned, false);
    assert.equal(observed[1].seen, false);
    assert.equal(observed[1].actioned, true);
    stop();
    preview.attentionInbox.dispose();
  }
});
