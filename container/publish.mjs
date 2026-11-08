import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { cp, mkdir, readFile, readdir, rm, writeFile } from "node:fs/promises";
import { downloadSource } from "../licensing/download-source.mjs";

const destination = "output/runtime";

await rm(destination, { recursive: true, force: true });
await mkdir(`${destination}/home`, { recursive: true });
await cp("package.json", `${destination}/package.json`);
await cp("package-lock.json", `${destination}/package-lock.json`);
const components = await readdir("src/components", { withFileTypes: true });

for (const component of components.filter((entry) => entry.isDirectory())) {
  const folder = `src/components/${component.name}`;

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
await rm(`${destination}/package-lock.json`);
await cp("dist", `${destination}/dist`, { recursive: true });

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
