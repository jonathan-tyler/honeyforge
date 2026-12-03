import { readFile, writeFile } from "node:fs/promises";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { format } from "prettier";

const lock = JSON.parse(await readFile("package-lock.json", "utf8"));
const packages = Object.entries(lock.packages)
  .filter(
    ([location, item]) => location.startsWith("node_modules/") && !item.link,
  )
  .map(([location, item]) => ({
    name: item.name ?? location.split("node_modules/").at(-1),
    version: item.version,
    paths: [location],
    origin: item.resolved,
    integrity: item.integrity,
    license: item.license ?? "UNRESOLVED",
    attribution: `Retain the upstream copyright and license files in ${location}.`,
    materialModifications:
      location === "node_modules/@opentui/core"
        ? "Test payloads omitted from runtime packaging; library and asset bytes unchanged"
        : "None",
    inclusion: item.dev
      ? "Development only"
      : location === "node_modules/@opentui/core/node_modules/typescript"
        ? "Compiler-only peer; excluded from runtime"
        : item.os && (!item.os.includes("linux") || !item.cpu?.includes("x64"))
          ? "Locked optional distribution; excluded from linux/amd64 runtime"
          : "Production dependency; platform selection applies",
  }));

if (packages.some((item) => item.license === "UNRESOLVED")) {
  throw new Error(
    "Resolve missing dependency license metadata before publishing the inventory.",
  );
}

const content = await format(
  JSON.stringify({ source: "ui/package-lock.json", packages }),
  { parser: "json" },
);

if (process.argv.includes("--check")) {
  assert.equal(
    await readFile("../licensing/dependencies.json", "utf8"),
    content,
    "Dependency license inventory is stale",
  );
  const base = JSON.parse(
    await readFile("../licensing/base-runtime.json", "utf8"),
  );
  const containerfile = await readFile(
    "apps/honeyforge-tui/Containerfile",
    "utf8",
  );

  const digest = [
    ...containerfile.matchAll(
      /^FROM registry\.access\.redhat\.com\/hi\/nodejs@(sha256:[a-f0-9]{64})/gm,
    ),
  ].at(-1)?.[1];
  assert.equal(
    base.digest,
    digest,
    "Runtime-base license inventory identifies a different digest",
  );
  const additions = JSON.parse(
    await readFile("../licensing/runtime-additions.json", "utf8"),
  );

  assert.ok(
    containerfile.includes(`FROM ${additions.sourceImage} AS build-base`),
    "Runtime additions must come from the pinned builder",
  );

  for (const file of [...additions.files, additions.npmNotice]) {
    assert.equal(
      createHash("sha256")
        .update(await readFile(file.path))
        .digest("hex"),
      file.sha256,
      `Runtime addition differs from its inventory: ${file.path}`,
    );
  }
} else {
  await writeFile("../licensing/dependencies.json", content);
}
console.log(
  `Inventoried ${packages.length} locked distributions, including platform-optional packages.`,
);
