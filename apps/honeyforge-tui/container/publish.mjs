import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { cp, mkdir, readFile, readdir, rm, writeFile } from "node:fs/promises";
import { downloadSource } from "../../../licensing/download-source.mjs";

const destination = "output/runtime";

await rm(destination, { recursive: true, force: true });
await mkdir(`${destination}/home`, { recursive: true });
await cp("package.json", `${destination}/package.json`);
await cp("package-lock.json", `${destination}/package-lock.json`);

// Publish only the executable and its declared capability workspaces, never reservations.
for (const folder of [
  "apps/honeyforge-tui",
  "components/attention-inbox-client",
  "components/planning-overview",
]) {
  await mkdir(`${destination}/${folder}`, { recursive: true });
  await cp(`${folder}/package.json`, `${destination}/${folder}/package.json`);
  await cp(`${folder}/dist`, `${destination}/${folder}/dist`, {
    recursive: true,
    filter: (source) => !source.endsWith(".tsbuildinfo"),
  });
}

execFileSync("npm", ["ci", "--omit=dev", "--include=optional"], {
  cwd: destination,
  stdio: "inherit",
});

// bun-ffi-structs requests a compiler peer, but its compiled runtime does not load it.
// Keep other peers (including web-tree-sitter) and all OpenTUI grammar assets intact.
await rm(`${destination}/node_modules/@opentui/core/node_modules/typescript`, {
  recursive: true,
  force: true,
});

for (const executable of ["tsc", "tsserver"]) {
  await rm(
    `${destination}/node_modules/@opentui/core/node_modules/.bin/${executable}`,
    {
      force: true,
    },
  );
}

// The upstream distribution includes test declarations and a test-only entrypoint.
for (const resource of [
  "tests",
  "testing",
  "testing.js",
  "testing.js.map",
  "testing.bun.js",
  "testing.bun.js.map",
  "testing.d.ts",
  "renderables/__tests__",
  "platform/test.d.ts",
  "platform/worker.node-test.d.ts",
]) {
  await rm(`${destination}/node_modules/@opentui/core/${resource}`, {
    recursive: true,
    force: true,
  });
}

await rm(`${destination}/package-lock.json`);

for (const filename of ["LICENSE.md", "THIRD_PARTY_NOTICES.md"]) {
  await cp(filename, `${destination}/${filename}`);
}

await cp("licensing", `${destination}/licensing`, {
  recursive: true,
  filter: (source) => !source.endsWith(".mjs"),
});
await mkdir(`${destination}/licensing/sources`, { recursive: true });
const sources = JSON.parse(await readFile("licensing/sources.json", "utf8"));

for (const source of sources) {
  console.log(`Downloading corresponding source: ${source.name}`);
  const bytes = await downloadSource(source.url);
  assert.equal(
    createHash("sha256").update(bytes).digest("hex"),
    source.sha256,
    source.name,
  );
  await writeFile(`${destination}/licensing/sources/${source.name}`, bytes);
}

const manifest = JSON.parse(await readFile("package.json", "utf8"));
const { name, version, type, license, engines, dependencies } = manifest;
await writeFile(
  `${destination}/package.json`,
  JSON.stringify(
    { name, version, type, license, engines, dependencies },
    null,
    2,
  ) + "\n",
);

// npm can create executable links even though no development packages are installed.
const installed = await readdir(`${destination}/node_modules`);
assert.ok(
  !installed.includes("typescript") &&
    !installed.includes("typescript-language-server") &&
    !installed.includes("eslint"),
);
console.log(
  "Published compiled ESM, production dependencies/native assets, notices, and relinking sources.",
);
