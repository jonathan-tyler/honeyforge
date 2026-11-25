import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { test } from "node:test";
import { createApplication } from "../dist/composition.js";

test("former planning startup is unavailable without touching a source or terminal", () => {
  for (const args of [
    ["--view", "planning"],
    ["--planning-source", "/source-that-does-not-exist"],
    ["--view", "planning", "--planning-source", "/source-that-does-not-exist"],
    ["--view", "inbox", "--planning-source", "."],
    ["--planning-source"],
    ["--view", "planning", "--scenario", "empty"],
  ]) {
    assert.throws(
      () => createApplication(args),
      /Built-in planning is unavailable/,
    );

    const result = spawnSync(
      process.execPath,
      ["apps/honeyforge-tui/dist/main.js", ...args],
      { encoding: "utf8", timeout: 5000 },
    );

    assert.equal(result.status, 1);
    assert.match(result.stderr, /Built-in planning is unavailable/);
    assert.ok(
      !(result.stdout + result.stderr).includes(`${String.fromCodePoint(27)}[`),
    );
    assert.doesNotMatch(result.stderr, /ENOENT|EACCES|FFI/);
  }
});

test("default and explicit inbox selection preserve fake scenarios", () => {
  for (const args of [
    [],
    ["--view", "inbox"],
    ["--view", "inbox", "--scenario", "empty"],
  ]) {
    const application = createApplication(args);

    assert.equal(application.view, "inbox");
    assert.match(application.preview.label, /FAKE/);
    application.preview.attentionInbox.dispose();
  }
});

test("unsupported and malformed inbox options fail before terminal setup", () => {
  for (const args of [
    ["--view", "other"],
    ["--scenario"],
    ["--scenario", "initial", "--scenario", "empty"],
    ["--refresh", "yes"],
  ]) {
    assert.throws(() => createApplication(args), /Usage:/);
  }
});
