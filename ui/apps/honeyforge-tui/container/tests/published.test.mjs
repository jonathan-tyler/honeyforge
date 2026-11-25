import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readFile, readdir, stat } from "node:fs/promises";
import path from "node:path";
import test from "node:test";

const root = path.resolve("output/runtime");

test("published runtime retains compiled packages, native assets, and legal resources", async () => {
  for (const filename of [
    "apps/honeyforge-tui/dist/main.js",
    "components/attention-inbox/dist/core/attention-inbox-component-application.js",
    "components/attention-inbox/dist/infrastructure/fake-attention-inbox-source.js",
    "components/planning-overview/dist/planning-overview-component.js",
    "node_modules/@honeyforge/attention-inbox-component/package.json",
    "node_modules/@honeyforge/planning-overview/package.json",
    "node_modules/@opentui/core-linux-x64/libopentui.so",
    "licensing/relinking.md",
    "licensing/yoga-LICENSE",
    "licensing/base-runtime.json",
    "licensing/runtime-additions.json",
  ]) {
    assert.ok((await stat(path.join(root, filename))).isFile(), filename);
  }

  for (const filename of ["LICENSE.md", "THIRD_PARTY_NOTICES.md"]) {
    assert.deepEqual(
      await readFile(path.join(root, filename)),
      await readFile(`../${filename}`),
    );
  }

  for (const notice of [
    "LICENSE",
    "LICENSE-GHOSTTY",
    "LICENSE-FFMPEG",
    "FFMPEG-SOURCE.md",
    "LICENSE-ZLIB",
    "LICENSE-LCMS2",
    "LICENSE-LIBWEBP",
    "PATENTS-LIBWEBP",
    "AUTHORS-LIBWEBP",
    "LICENSE-STB",
    "LICENSE-WUFFS",
  ]) {
    assert.ok(
      (
        await stat(
          path.join(root, "node_modules/@opentui/core-linux-x64", notice),
        )
      ).isFile(),
      notice,
    );
  }

  const assets = await readdir(
    path.join(root, "node_modules/@opentui/core/assets"),
    {
      recursive: true,
    },
  );

  for (const suffix of [".wasm", ".scm"]) {
    assert.ok(
      assets.some((filename) => filename.endsWith(suffix)),
      suffix,
    );
  }

  const sources = JSON.parse(
    await readFile("../licensing/sources.json", "utf8"),
  );

  for (const source of sources) {
    assert.equal(
      createHash("sha256")
        .update(
          await readFile(path.join(root, "licensing/sources", source.name)),
        )
        .digest("hex"),
      source.sha256,
      source.name,
    );
  }
});

test("published runtime omits application source, development tooling, and checkout state", async () => {
  const names = await readdir(root, { recursive: true });

  for (const filename of names) {
    const parts = filename.split(path.sep);

    assert.ok(
      !parts.some((part) =>
        [
          ".git",
          ".devcontainer",
          ".env",
          ".npmrc",
          "tests",
          "__tests__",
          "testing",
          "architecture",
        ].includes(part),
      ),
      filename,
    );
    assert.ok(!/(?:^|[.-])test[.-]/.test(parts.at(-1)), filename);
    assert.ok(!filename.endsWith(".tsbuildinfo"), filename);
    assert.ok(
      !filename.startsWith("node_modules/@opentui/core/testing."),
      filename,
    );
    assert.ok(
      !parts.some(
        (part, index) =>
          parts[index - 1] === "node_modules" &&
          [
            "typescript",
            "typescript-language-server",
            "eslint",
            "pyright",
            "@xterm",
          ].includes(part),
      ),
      filename,
    );
    assert.ok(
      !(parts[0] === "apps" || parts[0] === "components") ||
        (!parts.includes("src") &&
          (!filename.endsWith(".ts") || filename.endsWith(".d.ts"))),
      filename,
    );
  }

  const manifest = JSON.parse(
    await readFile(path.join(root, "package.json"), "utf8"),
  );

  assert.equal(manifest.devDependencies, undefined);
  assert.equal(manifest.scripts, undefined);
  assert.equal(manifest.workspaces, undefined);
});

test("installed runtime rejects unavailable planning without loading the terminal", () => {
  const result = spawnSync(
    process.execPath,
    ["apps/honeyforge-tui/dist/main.js", "--view", "planning"],
    { cwd: root, encoding: "utf8", timeout: 5000 },
  );

  assert.equal(result.status, 1);
  assert.match(result.stderr, /Built-in planning is unavailable/);
  assert.doesNotMatch(result.stderr, /ENOENT|EACCES|FFI|ERR_MODULE_NOT_FOUND/);
  assert.ok(
    !(result.stdout + result.stderr).includes(String.fromCodePoint(27)),
  );
});
