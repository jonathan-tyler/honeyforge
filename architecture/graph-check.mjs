import path from "node:path";
import { pathToFileURL } from "node:url";
import { compilerConfig, projects, within } from "./workspaces.mjs";

export function checkGraph(root) {
  const workspace = projects(root);
  const errors = [];
  const solution = compilerConfig(path.join(workspace.root, "tsconfig.json"));
  const packages = [...workspace.components, ...workspace.apps];
  const byName = new Map(
    packages.map((component) => [component.manifest.name, component]),
  );
  const rootReferences = new Set(
    (solution.projectReferences ?? []).map((reference) =>
      path.resolve(reference.path),
    ),
  );

  if (
    JSON.stringify(workspace.manifest.workspaces) !==
    JSON.stringify(["apps/*", "components/*"])
  ) {
    errors.push("Workspace ownership must be apps/* and components/*");
  }

  if (
    solution.fileNames.length !== 0 ||
    rootReferences.size !== packages.length ||
    packages.some(({ folder }) => !rootReferences.has(folder))
  ) {
    errors.push(
      "Root orchestration must compile no source and reference every workspace",
    );
  }

  if (Object.keys(workspace.manifest.dependencies ?? {}).length !== 0) {
    errors.push(
      "Runtime dependencies belong to app/component manifests, not root orchestration",
    );
  }

  const graph = new Map();

  for (const component of packages) {
    const { manifest, capability, folder } = component;
    const config = compilerConfig(path.join(folder, "tsconfig.json"));
    const isComponent = workspace.components.includes(component);

    if (isComponent) {
      const tests = compilerConfig(path.join(folder, "tsconfig.tests.json"));

      if (
        !tests.projectReferences?.some(
          (reference) => path.resolve(reference.path) === folder,
        ) ||
        tests.fileNames.some(
          (file) => !within(file, path.join(folder, "tests")),
        ) ||
        !within(tests.options.outDir ?? folder, path.join(folder, "tests"))
      ) {
        errors.push(
          `${capability}: tests must reference production and own separate test compilation/output`,
        );
      }

      const expectedExports = {
        ".": {
          types: `./dist/${capability}-component.d.ts`,
          import: `./dist/${capability}-component.js`,
        },
        "./component-factories": {
          types: `./dist/${capability}-component-factories.d.ts`,
          import: `./dist/${capability}-component-factories.js`,
        },
      };

      const expectedName =
        capability === "attention-inbox"
          ? "@honeyforge/attention-inbox-component"
          : `@honeyforge/${capability}`;

      if (
        manifest.name !== expectedName ||
        !manifest.private ||
        manifest.type !== "module" ||
        JSON.stringify(manifest.exports) !== JSON.stringify(expectedExports)
      ) {
        errors.push(
          `${capability}: invalid component identity or explicit exports`,
        );
      }

      if (
        !config.options.composite ||
        !config.options.declaration ||
        config.options.rootDir !== folder ||
        config.options.outDir !== path.join(folder, "dist") ||
        config.fileNames.some(
          (file) =>
            within(file, path.join(folder, "tests")) ||
            within(file, path.join(folder, "src")),
        )
      ) {
        errors.push(
          `${capability}: component compilation must own root/core/infrastructure, excluding tests and package-local src`,
        );
      }
    } else if (
      !config.options.composite ||
      config.options.rootDir !== path.join(folder, "src") ||
      config.options.outDir !== path.join(folder, "dist") ||
      config.fileNames.some((file) => !within(file, path.join(folder, "src")))
    ) {
      errors.push(
        `${capability}: app compilation must own only its src and dist`,
      );
    }

    if (
      packages.some(
        (other) =>
          other !== component &&
          config.fileNames.some((file) => within(file, other.folder)),
      )
    ) {
      errors.push(`${capability}: workspace compilation must be disjoint`);
    }

    const dependencies = Object.keys({
      ...manifest.dependencies,
      ...manifest.devDependencies,
      ...manifest.peerDependencies,
      ...manifest.optionalDependencies,
    });
    const edges = dependencies.filter((name) =>
      name.startsWith("@honeyforge/"),
    );
    graph.set(manifest.name, edges);

    for (const name of edges) {
      if (!byName.has(name)) {
        errors.push(`${capability}: unknown workspace dependency ${name}`);
      } else if (workspace.apps.includes(byName.get(name))) {
        errors.push(`${capability}: apps are not component dependencies`);
      }
    }

    const references = new Set(
      (config.projectReferences ?? []).map((reference) =>
        path.resolve(reference.path),
      ),
    );
    const expected = edges
      .filter((name) => byName.has(name))
      .map((name) => byName.get(name).folder);

    if (
      references.size !== expected.length ||
      expected.some((folder) => !references.has(folder))
    ) {
      errors.push(
        `${capability}: manifest dependencies and project references disagree`,
      );
    }
  }

  const visiting = new Set();
  const visited = new Set();

  function visit(name) {
    if (visiting.has(name)) {
      errors.push(`Package dependency cycle at ${name}`);
      return;
    }

    if (visited.has(name)) {
      return;
    }

    visiting.add(name);

    for (const edge of graph.get(name) ?? []) {
      visit(edge);
    }

    visiting.delete(name);
    visited.add(name);
  }

  for (const name of graph.keys()) {
    visit(name);
  }

  return errors;
}

if (
  process.argv[1] &&
  import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href
) {
  const errors = checkGraph(process.argv[2] ?? process.cwd());

  if (errors.length > 0) {
    console.error(errors.join("\n"));
    process.exitCode = 1;
  } else {
    console.log(
      "Workspace manifests and TypeScript project graph satisfy ownership policy.",
    );
  }
}
