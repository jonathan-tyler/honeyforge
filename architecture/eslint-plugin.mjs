import path from "node:path";
import ts from "typescript";
import { ESLintUtils } from "@typescript-eslint/utils";
import { projects, within } from "./workspaces.mjs";

const boundaries = ESLintUtils.RuleCreator(
  (name) => `https://eslint.org/docs/latest/extend/custom-rules#${name}`,
)({
  name: "boundaries",
  meta: {
    type: "problem",
    docs: {
      description:
        "Enforce resolved component imports, layer direction, and semantic public surfaces.",
    },
    schema: [
      {
        type: "object",
        properties: { root: { type: "string" } },
        required: ["root"],
        additionalProperties: false,
      },
    ],
    messages: {
      import:
        "Use a resolved, declared public component entry point; factories are restricted to composition.",
      direction:
        "Component core must not depend on concrete infrastructure, factories, host code, or tests.",
      surface:
        "Public contracts must not expose implementation symbols; factories must have explicit public return contracts.",
      unresolved: "Module cannot be resolved by the active TypeScript project.",
      computed:
        "Computed module loading is not supported by the static ownership policy.",
    },
  },
  defaultOptions: [{}],
  create(context, [options]) {
    const services = ESLintUtils.getParserServices(context);
    const program = services.program;
    const checker = program.getTypeChecker();
    const workspace = projects(options.root);
    const filename = path.resolve(context.filename);
    const owner = (file) =>
      workspace.components.find((component) => within(file, component.folder));
    const current = owner(filename);
    const app = workspace.apps.find((candidate) =>
      within(filename, candidate.folder),
    );
    const composition =
      app && filename === path.join(app.folder, "src/composition.ts");

    function inspect(source, node) {
      if (typeof source !== "string") {
        context.report({ node, messageId: "computed" });
        return;
      }

      if (source.startsWith("node:")) {
        return;
      }

      const resolved = ts.resolveModuleName(
        source,
        filename,
        program.getCompilerOptions(),
        ts.sys,
      ).resolvedModule;

      if (!resolved) {
        context.report({ node, messageId: "unresolved" });
        return;
      }

      const target = path.resolve(resolved.resolvedFileName);
      const provider = owner(target);
      const inCore =
        current && within(filename, path.join(current.folder, "core"));

      if (
        inCore &&
        (within(target, path.join(current.folder, "infrastructure")) ||
          target.includes("-component-factories.") ||
          workspace.apps.some((candidate) =>
            within(target, candidate.folder),
          ) ||
          (provider && within(target, path.join(provider.folder, "tests"))))
      ) {
        context.report({ node, messageId: "direction" });
        return;
      }

      if (
        provider &&
        target.includes("-component-factories.") &&
        !composition
      ) {
        context.report({ node, messageId: "import" });
        return;
      }

      if (
        current &&
        workspace.apps.some((candidate) => within(target, candidate.folder))
      ) {
        context.report({ node, messageId: "direction" });
        return;
      }

      if (!provider || provider === current) {
        return;
      }

      const publicName = provider.manifest.name;
      const factories = source === `${publicName}/component-factories`;
      const stem = `${provider.capability}-component${factories ? "-factories" : ""}`;
      const entryFiles = [
        path.join(provider.folder, `${stem}.ts`),
        path.join(provider.folder, `dist/${stem}.d.ts`),
      ];
      const consumerManifest =
        current?.manifest ?? app?.manifest ?? workspace.manifest;
      const declared = {
        ...consumerManifest.dependencies,
        ...consumerManifest.peerDependencies,
        ...consumerManifest.optionalDependencies,
      };

      if (
        !declared[publicName] ||
        (!factories && source !== publicName) ||
        (factories && !composition) ||
        !entryFiles.includes(target)
      ) {
        context.report({ node, messageId: "import" });
      }
    }

    function inspectSurface(node) {
      if (
        !current ||
        ![
          `${current.capability}-component.ts`,
          `${current.capability}-component-factories.ts`,
        ].includes(path.basename(filename))
      ) {
        return;
      }

      const sourceFile = program.getSourceFile(filename);
      const moduleSymbol =
        sourceFile && checker.getSymbolAtLocation(sourceFile);

      if (!moduleSymbol) {
        return;
      }

      const factories = filename.endsWith("-component-factories.ts");
      const seen = new Set();

      function privateSymbol(symbol) {
        return symbol?.declarations?.some((declaration) => {
          const file = declaration.getSourceFile().fileName;

          return (
            owner(file) &&
            (file.includes(`${path.sep}infrastructure${path.sep}`) ||
              ts.isClassDeclaration(declaration) ||
              (!factories && file.includes("-component-factories.")))
          );
        });
      }

      function exposed(type) {
        if (!type || seen.has(type)) {
          return false;
        }

        seen.add(type);

        if (privateSymbol(type.aliasSymbol) || privateSymbol(type.symbol)) {
          return true;
        }

        if (type.isUnionOrIntersection?.() && type.types.some(exposed)) {
          return true;
        }

        if (
          type.aliasTypeArguments?.some(exposed) ||
          (type.objectFlags & ts.ObjectFlags.Reference &&
            checker.getTypeArguments(type).some(exposed))
        ) {
          return true;
        }

        // Do not walk standard-library internals, but inspect their generic arguments above.
        if (
          type.symbol?.declarations?.every(
            (declaration) =>
              !within(declaration.getSourceFile().fileName, workspace.root) ||
              program.isSourceFileDefaultLibrary(declaration.getSourceFile()),
          )
        ) {
          return false;
        }

        for (const signature of [
          ...type.getCallSignatures(),
          ...type.getConstructSignatures(),
        ]) {
          if (
            exposed(signature.getReturnType()) ||
            signature
              .getParameters()
              .some((parameter) =>
                exposed(
                  checker.getTypeOfSymbolAtLocation(
                    parameter,
                    parameter.valueDeclaration ?? sourceFile,
                  ),
                ),
              )
          ) {
            return true;
          }
        }

        return type
          .getProperties()
          .some((property) =>
            exposed(
              checker.getTypeOfSymbolAtLocation(
                property,
                property.valueDeclaration ?? sourceFile,
              ),
            ),
          );
      }

      for (let symbol of checker.getExportsOfModule(moduleSymbol)) {
        if (symbol.flags & ts.SymbolFlags.Alias) {
          symbol = checker.getAliasedSymbol(symbol);
        }

        const declaration = symbol.valueDeclaration ?? symbol.declarations?.[0];
        const type =
          symbol.flags & ts.SymbolFlags.Type
            ? checker.getDeclaredTypeOfSymbol(symbol)
            : checker.getTypeOfSymbolAtLocation(
                symbol,
                declaration ?? sourceFile,
              );
        const invalidFactory =
          factories &&
          (!declaration ||
            (ts.isFunctionDeclaration(declaration)
              ? !declaration.type ||
                !/^create[A-Z].*Component$/.test(symbol.name)
              : !ts.isInterfaceDeclaration(declaration) ||
                !/^Create[A-Z].*Options$/.test(symbol.name)));

        if (invalidFactory || privateSymbol(symbol) || exposed(type)) {
          context.report({ node, messageId: "surface" });
        }
      }
    }

    return {
      ImportDeclaration(node) {
        inspect(node.source.value, node);
      },
      ExportNamedDeclaration(node) {
        if (node.source) {
          inspect(node.source.value, node);
        }
      },
      ExportAllDeclaration(node) {
        inspect(node.source.value, node);
      },
      ImportExpression(node) {
        inspect(
          node.source.type === "Literal" ? node.source.value : undefined,
          node,
        );
      },
      TSImportType(node) {
        inspect(node.source?.value ?? node.argument?.literal?.value, node);
      },
      TSExternalModuleReference(node) {
        inspect(node.expression.value, node);
      },
      CallExpression(node) {
        if (
          node.callee.type === "Identifier" &&
          node.callee.name === "require"
        ) {
          inspect(
            node.arguments[0]?.type === "Literal"
              ? node.arguments[0].value
              : undefined,
            node,
          );
        }
      },
      "Program:exit": inspectSurface,
    };
  },
});

export default { rules: { boundaries } };
