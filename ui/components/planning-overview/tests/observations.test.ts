import assert from "node:assert/strict";
import { test } from "node:test";
import type { PlanningOverviewComponent } from "@honeyforge/planning-overview";
import { PlanningOverviewComponentApplication } from "#core/planning-overview-component-application";
import type { PlanningRecord } from "#core/planning-read";

await test("one complete immutable observation scopes repeated IDs by ancestors at any depth", async () => {
  const planning: PlanningOverviewComponent =
    new PlanningOverviewComponentApplication("/selected", {
      read: () =>
        Promise.resolve([
          { id: "root", name: "Root", status: "done", locator: "b" },
          {
            id: "child",
            name: "Child",
            status: null,
            locator: "b/c",
            parentLocator: "b",
          },
          {
            id: "leaf",
            name: "Leaf",
            status: "reviewing",
            locator: "b/c/d",
            parentLocator: "b/c",
          },
          {
            id: "deep",
            name: "Deep",
            status: "custom",
            locator: "b/c/d/e",
            parentLocator: "b/c/d",
          },
          { id: "other", name: "Other", status: null, locator: "a" },
          {
            id: "child",
            name: "Repeated",
            status: "",
            locator: "a/c",
            parentLocator: "a",
          },
        ]),
    });

  const observation = await planning.read();

  assert.equal(observation.state, "ready");

  if (observation.state !== "ready") {
    throw new Error("Expected a successful observation");
  }

  assert.deepEqual(
    observation.roots.map((row) => row.id),
    ["other", "root"],
  );
  assert.equal(observation.roots[0].children[0].status, "Not recorded");
  assert.notEqual(
    observation.roots[0].children[0].identity,
    observation.roots[1].children[0].identity,
  );
  assert.equal(
    observation.roots[1].children[0].children[0].children[0].status,
    "custom",
  );
  assert.ok(Object.isFrozen(observation.roots[1].children[0]));
  assert.ok(Object.isFrozen(observation.roots[1].children));
  assert.ok(!Number.isNaN(Date.parse(observation.observedAt)));
  assert.equal(await planning.read(), observation);
});

for (const [label, records, diagnostic] of [
  [
    "missing parent",
    [
      {
        id: "child",
        name: "Child",
        status: null,
        locator: "child",
        parentLocator: "absent",
      },
    ],
    /Missing canonical parent/,
  ],
  [
    "cycle",
    [
      { id: "a", name: "A", status: null, locator: "a", parentLocator: "b" },
      { id: "b", name: "B", status: null, locator: "b", parentLocator: "a" },
    ],
    /cyclic containment/,
  ],
  [
    "duplicate location",
    [
      { id: "a", name: "A", status: null, locator: "a" },
      { id: "b", name: "B", status: null, locator: "a" },
    ],
    /Duplicate source location/,
  ],
  [
    "duplicate scoped identity",
    [
      { id: "a", name: "A", status: null, locator: "a" },
      { id: "a", name: "Other", status: null, locator: "b" },
    ],
    /Duplicate scoped identity/,
  ],
] satisfies [string, PlanningRecord[], RegExp][]) {
  await test(`invalid ${label} yields no successful partial observation`, async () => {
    const planning: PlanningOverviewComponent =
      new PlanningOverviewComponentApplication("/selected", {
        read: () => Promise.resolve(records),
      });
    const outcome = await planning.read();

    assert.equal(outcome.state, "error");

    if (outcome.state !== "error") {
      throw new Error("Expected a failed read");
    }

    assert.match(outcome.diagnostic, diagnostic);
    assert.ok(Object.isFrozen(outcome));
  });
}

await test("empty observations and failed reads remain distinct retained outcomes", async () => {
  const empty: PlanningOverviewComponent =
    new PlanningOverviewComponentApplication("selected", {
      read: () => Promise.resolve([]),
    });

  const failed: PlanningOverviewComponent =
    new PlanningOverviewComponentApplication("selected", {
      read: () => Promise.reject(new Error("Source unavailable")),
    });

  const ready = await empty.read();
  const error = await failed.read();

  assert.equal(ready.state, "ready");

  if (ready.state !== "ready") {
    throw new Error("Expected an empty successful observation");
  }

  assert.deepEqual(ready.roots, []);
  assert.equal(error.state, "error");

  if (error.state !== "error") {
    throw new Error("Expected a failed read");
  }

  assert.equal(error.diagnostic, "Source unavailable");
  assert.equal(await empty.read(), ready);
  assert.equal(await failed.read(), error);
});
