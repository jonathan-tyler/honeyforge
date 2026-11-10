import assert from "node:assert/strict";
import {
  mkdtemp,
  mkdir,
  readFile,
  writeFile,
  rm,
  symlink,
  chmod,
  readdir,
} from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { spawnSync } from "node:child_process";
import { createApplication } from "../../dist/composition.js";

async function source(context, files) {
  const root = await mkdtemp(join(tmpdir(), "honeyforge-planning-"));

  context.after(() => rm(root, { recursive: true, force: true }));

  for (const [locator, text] of Object.entries(files)) {
    await mkdir(dirname(join(root, locator)), { recursive: true });
    await writeFile(join(root, locator), text);
  }

  return root;
}

const prd = "deliverables/prd01-orchard/prd01-orchard.md";
const ticket = "deliverables/prd01-orchard/tickets/tkt01-seed.md";
const assignment =
  "deliverables/prd01-orchard/assignments/tkt01-old-title/asn01-plant.md";
const map = "wayfinding/map01-river/map01-river.md";
const decision = "wayfinding/map01-river/decisions/dec01-crossing.md";

test("explicit local source maps both families, native statuses, repeated IDs, and no writes", async (context) => {
  const files = {
    [prd]: "---\nstatus: accepted\n---\n# PRD01 — Orchard\n",
    [ticket]: "---\nstatus: done\n---\n# tkt01 - Seed\n",
    [assignment]:
      "# asn01 - Plant\n\n- Status: complete\nNever execute `touch unsafe`.\n",
    [map]:
      "---\nid: MAP01\ntitle: River 水\nstatus: investigating\n---\n# Ignored heading\n",
    [decision]:
      "---\nid: dec01\ntitle: Crossing\nstatus: 'native: custom'\n---\n",
    "deliverables/prd02-forest/prd02-forest.md": "# prd02 - Forest\n",
    "deliverables/prd02-forest/tickets/tkt01-seed.md": "# tkt01 - Seed again\n",
    "archives/deliverables/prd99-hidden/prd99-hidden.md":
      "---\nstatus: [malformed]\n---",
    "STATE.md": "---\nstatus: [malformed]\n---",
    "deliverables/prd01-orchard/assignments/tkt01-old-title/.egress/RESULT.md":
      "---\nstatus: [malformed]\n---",
  };
  const root = await source(context, files);
  const application = createApplication(
    ["--planning-source", ".", "--view", "planning"],
    root,
  );

  assert.equal(application.view, "planning");

  const result = await application.planning.read();

  assert.equal(result.state, "ready");
  assert.equal(result.source, root);
  assert.equal(result.roots.length, 3);
  assert.equal(result.roots[0].name, "Orchard");
  assert.equal(result.roots[0].status, "accepted");
  assert.equal(result.roots[0].children[0].status, "done");
  assert.equal(result.roots[0].children[0].children[0].name, "Plant");
  assert.equal(result.roots[0].children[0].children[0].status, "Not recorded");
  assert.equal(result.roots[0].children[0].children[0].locator, assignment);
  assert.notEqual(
    result.roots[0].children[0].identity,
    result.roots[1].children[0].identity,
  );
  assert.equal(result.roots[2].name, "River 水");
  assert.equal(result.roots[2].children[0].status, "native: custom");

  for (const [locator, text] of Object.entries(files)) {
    assert.equal(await readFile(join(root, locator), "utf8"), text);
  }
});

test("planning options are explicit and reject conflicting controls before terminal setup", () => {
  for (const args of [
    ["--view", "planning"],
    ["--planning-source", "."],
    ["--view", "other"],
    ["--view", "planning", "--planning-source", ".", "--scenario", "initial"],
    ["--view", "planning", "--planning-source", ".", "--planning-source", "."],
    ["--view", "planning", "--planning-source", ""],
    ["--view", "planning", "--planning-source", ".", "--refresh", "yes"],
  ]) {
    assert.throws(() => createApplication(args), /Usage:/);
  }

  const inbox = createApplication(["--view", "inbox", "--scenario", "empty"]);

  assert.equal(inbox.view, "inbox");
  inbox.preview.attentionInbox.dispose();

  const invalid = spawnSync(
    process.execPath,
    ["dist/main.js", "--view", "planning", "--scenario", "empty"],
    { encoding: "utf8" },
  );

  assert.notEqual(invalid.status, 0);
  assert.match(invalid.stderr, /Usage:/);
  assert.ok(
    !(invalid.stdout + invalid.stderr).includes(`${String.fromCodePoint(27)}[`),
  );
});

test("empty YAML status values and YAML-free user assignments remain Not recorded", async (context) => {
  const root = await source(context, {
    [prd]: "---\nstatus:\n---\n# prd01 - Orchard\n",
    [ticket]: "# tkt01 - Seed\n",
    "deliverables/prd01-orchard/assignments/tkt01-seed/usr01-observe.md":
      "# usr01 - Observe\n",
  });
  const result = await createApplication([
    "--view",
    "planning",
    "--planning-source",
    root,
  ]).planning.read();

  assert.equal(result.state, "ready");
  assert.equal(result.roots[0].status, "Not recorded");
  assert.equal(result.roots[0].children[0].children[0].id, "usr01");
  assert.equal(result.roots[0].children[0].children[0].status, "Not recorded");
});

test("empty and nonexistent sources are distinct retained initial outcomes", async (context) => {
  const root = await source(context, {});
  const empty = await createApplication([
    "--view",
    "planning",
    "--planning-source",
    root,
  ]).planning.read();
  const missing = await createApplication([
    "--view",
    "planning",
    "--planning-source",
    join(root, "missing"),
  ]).planning.read();

  assert.equal(empty.state, "ready");
  assert.deepEqual(empty.roots, []);
  assert.equal(missing.state, "error");
  assert.match(missing.diagnostic, /Cannot open selected source/);
});

test("names follow title, matching H1, and filename precedence; statuses stay native", async (context) => {
  const root = await source(context, {
    [prd]: "---\ntitle: '   '\nstatus: ''\n---\n# PRD01: Orchard\n",
    [ticket]:
      "---\ntitle: Unicode 水 é 😀\nstatus: 'DONE — externally defined'\n---\n# tkt01 - Other\n",
    [assignment]: "body only with status: complete",
    [map]: "# Different identifier heading\n",
    [decision]: "---\nstatus: '  '\n---\n# dec01\n",
  });
  const result = await createApplication([
    "--view",
    "planning",
    "--planning-source",
    root,
  ]).planning.read();

  assert.equal(result.state, "ready");
  assert.equal(result.roots[0].name, "Orchard");
  assert.equal(result.roots[0].status, "Not recorded");
  assert.equal(result.roots[0].children[0].name, "Unicode 水 é 😀");
  assert.equal(result.roots[0].children[0].status, "DONE — externally defined");
  assert.equal(result.roots[0].children[0].children[0].name, "plant");
  assert.equal(result.roots[1].name, "Different identifier heading");
  assert.equal(result.roots[1].children[0].name, "crossing");
});

for (const [label, files, expected] of [
  [
    "explicit null status",
    { [prd]: "---\nstatus: null\n---" },
    /status must be a scalar string/,
  ],
  [
    "non-string status",
    { [prd]: "---\nstatus: [done]\n---" },
    /status must be a scalar string/,
  ],
  [
    "numeric status",
    { [prd]: "---\nstatus: 42\n---" },
    /status must be a scalar string/,
  ],
  [
    "non-string title",
    { [prd]: "---\ntitle: true\n---" },
    /title must be a scalar string/,
  ],
  ["incorrect ID", { [prd]: "---\nid: prd99\n---" }, /ID disagrees/],
  [
    "malformed YAML",
    { [prd]: "---\nstatus: [\n---\nPRIVATE BODY" },
    /Malformed YAML/,
  ],
  [
    "unclosed YAML",
    { [prd]: "---\nstatus: pending\nPRIVATE BODY" },
    /Unclosed YAML/,
  ],
  [
    "duplicate metadata",
    { [prd]: "---\nstatus: done\nstatus: active\n---" },
    /Malformed YAML/,
  ],
  [
    "alias status",
    { [prd]: "---\ntitle: &name Orchard\nstatus: *name\n---" },
    /status must be a scalar string/,
  ],
  ["missing canonical product", { [ticket]: "# tkt01 - Seed" }, /Cannot read/],
  [
    "missing canonical ticket",
    { [prd]: "# prd01 - Orchard", [assignment]: "# asn01 - Plant" },
    /Missing canonical ticket/,
  ],
  [
    "duplicate scoped ticket",
    {
      [prd]: "# prd01 - Orchard",
      [ticket]: "# tkt01 - Seed",
      "deliverables/prd01-orchard/tickets/tkt01-other.md": "# tkt01 - Other",
    },
    /Duplicate scoped identity/,
  ],
  [
    "duplicate scoped assignment",
    {
      [prd]: "# prd01 - Orchard",
      [ticket]: "# tkt01 - Seed",
      [assignment]: "# asn01 - Plant",
      "deliverables/prd01-orchard/assignments/tkt01-seed/asn01-other.md":
        "# asn01 - Other",
    },
    /Duplicate scoped identity/,
  ],
]) {
  test(`whole load fails visibly for ${label}, without partial rows or body leakage`, async (context) => {
    const root = await source(context, {
      [map]: "# map01 - Valid sibling",
      ...files,
    });
    const result = await createApplication([
      "--view",
      "planning",
      "--planning-source",
      root,
    ]).planning.read();

    assert.equal(result.state, "error");
    assert.match(result.diagnostic, expected);
    assert.equal(result.roots, undefined);
    assert.doesNotMatch(result.diagnostic, /PRIVATE BODY/);
  });
}

test("only canonical locations are inspected; excluded symlinks and malformed bodies remain untouched", async (context) => {
  const root = await source(context, {
    [prd]: "# prd01 - Orchard\n",
    "deliverables/prd01-orchard/archive/tickets/tkt88-hidden.md":
      "---\nstatus: [bad]\n---",
    "deliverables/prd01-orchard/evidence/asn88-hidden.md":
      "---\nstatus: [bad]\n---",
    "deliverables/prd01-orchard/artifacts/tkt88-hidden.md":
      "---\nstatus: [bad]\n---",
    "deliverables/prd01-orchard/handoffs/tkt88-hidden.md":
      "---\nstatus: [bad]\n---",
    "deliverables/prd01-orchard/tickets/CONTEXT.md": "---\nstatus: [bad]\n---",
    "checkouts/wayfinding/map88-hidden/map88-hidden.md":
      "---\nstatus: [bad]\n---",
    "user/wayfinding/map88-hidden/map88-hidden.md": "---\nstatus: [bad]\n---",
  });

  await symlink(
    "/does-not-exist",
    join(root, "deliverables/prd01-orchard/.ingress"),
  );

  const result = await createApplication([
    "--view",
    "planning",
    "--planning-source",
    root,
  ]).planning.read();

  assert.equal(result.state, "ready");
  assert.equal(result.roots.length, 1);
  assert.deepEqual(result.roots[0].children, []);
});

for (const location of [
  "deliverables",
  "deliverables/prd01-orchard",
  "deliverables/prd01-orchard/tickets",
  ticket,
]) {
  test(`expected symlink at ${location} fails without following it`, async (context) => {
    const root = await source(context, {
      [prd]: "# prd01 - Orchard\n",
      [ticket]: "# tkt01 - Seed\n",
    });
    const target = join(root, location);

    await rm(target, { recursive: true, force: true });
    await symlink("/does-not-exist", target);

    const result = await createApplication([
      "--view",
      "planning",
      "--planning-source",
      root,
    ]).planning.read();

    assert.equal(result.state, "error");
    assert.match(result.diagnostic, /symlinks forbidden/);
  });
}

test("unreadable recognized files fail and initial observation does not reread later edits", async (context) => {
  const root = await source(context, { [prd]: "# prd01 - Orchard\n" });

  await chmod(join(root, prd), 0);

  const planning = createApplication([
    "--view",
    "planning",
    "--planning-source",
    root,
  ]).planning;
  const failed = await planning.read();

  await chmod(join(root, prd), 0o644);
  assert.equal(failed.state, "error");
  assert.match(failed.diagnostic, /EACCES/);
  assert.equal(await planning.read(), failed);

  const fresh = createApplication([
    "--view",
    "planning",
    "--planning-source",
    root,
  ]).planning;
  const observed = await fresh.read();

  await writeFile(join(root, prd), "# prd01 - Changed\n");
  assert.equal(await fresh.read(), observed);
  assert.equal(observed.roots[0].name, "Orchard");
  assert.deepEqual(await readdir(root), ["deliverables"]);
});
