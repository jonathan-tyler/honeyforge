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
