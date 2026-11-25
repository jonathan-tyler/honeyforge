import assert from "node:assert/strict";
import {
  cp,
  mkdir,
  mkdtemp,
  readFile,
  rename,
  rm,
  symlink,
  writeFile,
} from "node:fs/promises";
import { execFileSync } from "node:child_process";
import path from "node:path";
import test from "node:test";
import { ESLint } from "eslint";
import tseslint from "typescript-eslint";
import plugin from "../eslint-plugin.mjs";
import { checkGraph } from "../graph-check.mjs";

const fixture = path.resolve("architecture/tests/fixtures/workspace");

async function workspace(t) {
  await mkdir("tests/output", { recursive: true });
  const root = await mkdtemp(path.resolve("tests/output/boundaries-"));

  t.after(() => rm(root, { recursive: true, force: true }));
  await cp(fixture, root, { recursive: true });
  await mkdir(path.join(root, "node_modules/@honeyforge"), { recursive: true });
  await symlink(
    path.join(root, "components/sample"),
    path.join(root, "node_modules/@honeyforge/sample"),
  );
  execFileSync(process.execPath, [
    path.resolve("node_modules/typescript/bin/tsc"),
    "--build",
    path.join(root, "components/sample/tsconfig.json"),
  ]);

  return root;
}

async function lint(root, filename, project = "./tsconfig.lint.json") {
  const eslint = new ESLint({
    cwd: root,
    overrideConfigFile: true,
    overrideConfig: [
      {
        files: ["**/*.ts"],
        languageOptions: {
          parser: tseslint.parser,
          parserOptions: {
            project,
            tsconfigRootDir: root,
          },
        },
        plugins: { ownership: plugin },
        rules: { "ownership/boundaries": ["error", { root }] },
      },
    ],
  });

  return (await eslint.lintFiles([filename])).flatMap(
    (result) => result.messages,
  );
}

test("public imports and composition satisfy both architecture authorities", async (t) => {
  const root = await workspace(t);

  assert.deepEqual(
    await lint(root, "apps/honeyforge-tui/src/composition.ts"),
    [],
  );
  assert.deepEqual(
    await lint(root, "apps/honeyforge-tui/src/terminal/valid.ts"),
    [],
  );
  assert.deepEqual(
    await lint(root, "components/sample/sample-component.ts"),
    [],
  );
  assert.deepEqual(
    await lint(root, "components/sample/sample-component-factories.ts"),
    [],
  );
  assert.deepEqual(checkGraph(root), []);
});

for (const name of [
  "deep",
  "relative",
  "alias-type",
  "factory",
  "dynamic",
  "reexport",
  "import-type",
  "require",
  "unresolved",
  "computed",
]) {
  test(`resolved import policy rejects ${name} bypass`, async (t) => {
    const root = await workspace(t);
    const source = await readFile(
      `architecture/tests/fixtures/cases/${name}.ts`,
      "utf8",
    );

    await writeFile(
      path.join(root, "apps/honeyforge-tui/src/terminal/invalid.ts"),
      source,
    );
    const messages = await lint(
      root,
      "apps/honeyforge-tui/src/terminal/invalid.ts",
    );
    const expected =
      name === "unresolved"
        ? "unresolved"
        : name === "computed"
          ? "computed"
          : "import";

    assert.ok(
      messages.some(
        (message) =>
          message.ruleId === "ownership/boundaries" &&
          message.messageId === expected,
      ),
      JSON.stringify(messages),
    );
  });
}

test("core cannot import concrete infrastructure even through an alias", async (t) => {
  const root = await workspace(t);
  await writeFile(
    path.join(root, "components/sample/core/invalid.ts"),
    await readFile("architecture/tests/fixtures/cases/alias-type.ts"),
  );

  assert.ok(
    (await lint(root, "components/sample/core/invalid.ts")).some(
      (message) => message.messageId === "direction",
    ),
  );
});

for (const name of ["barrel", "inferred", "nested", "array-exposure"]) {
  test(`public surface rejects ${name} implementation exposure`, async (t) => {
    const root = await workspace(t);
    await writeFile(
      path.join(root, "components/sample/sample-component.ts"),
      await readFile(`architecture/tests/fixtures/cases/${name}.ts`),
    );

    assert.ok(
      (await lint(root, "components/sample/sample-component.ts")).some(
        (message) => message.messageId === "surface",
      ),
    );
  });
}

test("public readonly observations terminate with workspace-installed library types", async (t) => {
  const root = await workspace(t);

  await writeFile(
    path.join(root, "components/sample/sample-component.ts"),
    await readFile("architecture/tests/fixtures/cases/observations.ts"),
  );
  assert.deepEqual(
    await lint(root, "components/sample/sample-component.ts"),
    [],
  );
  assert.deepEqual(
    await lint(
      path.resolve("."),
      "components/attention-inbox/attention-inbox-component.ts",
      "./components/attention-inbox/tsconfig.json",
    ),
    [],
  );
});

test("manifest authority rejects undeclared package edges and cycles", async (t) => {
  const root = await workspace(t);
  const manifestPath = path.join(root, "components/sample/package.json");
  const manifest = JSON.parse(await readFile(manifestPath, "utf8"));
  manifest.dependencies = { "@honeyforge/absent": "0.0.0" };

  await writeFile(manifestPath, JSON.stringify(manifest));
  assert.ok(
    checkGraph(root).some((message) => message.includes("unknown workspace")),
  );

  manifest.dependencies = { "@honeyforge/sample": "0.0.0" };
  await writeFile(manifestPath, JSON.stringify(manifest));
  assert.ok(checkGraph(root).some((message) => message.includes("cycle")));
});

test("attention inbox has a distinct component identity without changing other capabilities", async (t) => {
  const root = await workspace(t);
  const component = path.join(root, "components/attention-inbox");

  await cp(path.join(root, "components/sample"), component, {
    recursive: true,
  });

  for (const suffix of ["component", "component-factories"]) {
    await rename(
      path.join(component, `sample-${suffix}.ts`),
      path.join(component, `attention-inbox-${suffix}.ts`),
    );
  }

  const manifestPath = path.join(component, "package.json");
  const manifest = JSON.parse(await readFile(manifestPath, "utf8"));

  manifest.name = "@honeyforge/attention-inbox-component";
  manifest.exports = {
    ".": {
      types: "./dist/attention-inbox-component.d.ts",
      import: "./dist/attention-inbox-component.js",
    },
    "./component-factories": {
      types: "./dist/attention-inbox-component-factories.d.ts",
      import: "./dist/attention-inbox-component-factories.js",
    },
  };

  await writeFile(manifestPath, JSON.stringify(manifest));

  const configPath = path.join(root, "tsconfig.json");
  const config = JSON.parse(await readFile(configPath, "utf8"));

  config.references.push({ path: "components/attention-inbox" });
  await writeFile(configPath, JSON.stringify(config));
  assert.deepEqual(checkGraph(root), []);

  manifest.name = "@honeyforge/attention-inbox";
  await writeFile(manifestPath, JSON.stringify(manifest));
  assert.ok(
    checkGraph(root).some((message) =>
      message.includes("attention-inbox: invalid component identity"),
    ),
  );

  manifest.name = "@honeyforge/attention-inbox-component";
  await writeFile(manifestPath, JSON.stringify(manifest));

  const samplePath = path.join(root, "components/sample/package.json");
  const sample = JSON.parse(await readFile(samplePath, "utf8"));

  sample.name = "@honeyforge/sample-component";
  await writeFile(samplePath, JSON.stringify(sample));
  assert.ok(
    checkGraph(root).some((message) =>
      message.includes("sample: invalid component identity"),
    ),
  );
});

test("app dependencies must agree with its project references", async (t) => {
  const root = await workspace(t);
  const manifestPath = path.join(root, "apps/honeyforge-tui/package.json");
  const manifest = JSON.parse(await readFile(manifestPath, "utf8"));

  manifest.dependencies = {};
  await writeFile(manifestPath, JSON.stringify(manifest));
  assert.ok(
    checkGraph(root).some((message) =>
      message.includes("manifest dependencies and project references disagree"),
    ),
  );
});

test("root orchestration must not double-include workspace source", async (t) => {
  const root = await workspace(t);
  const configPath = path.join(root, "tsconfig.json");
  const config = JSON.parse(await readFile(configPath, "utf8"));

  config.include = ["components/**/*.ts"];
  await writeFile(configPath, JSON.stringify(config));
  assert.ok(
    checkGraph(root).some((message) =>
      message.includes("Root orchestration must compile no source"),
    ),
  );
});

test("component core cannot depend on an app through a filesystem path", async (t) => {
  const root = await workspace(t);

  await writeFile(
    path.join(root, "components/sample/core/invalid.ts"),
    'export { name } from "../../../apps/honeyforge-tui/src/terminal/valid.js";',
  );
  assert.ok(
    (await lint(root, "components/sample/core/invalid.ts")).some(
      (message) => message.messageId === "direction",
    ),
  );
});
