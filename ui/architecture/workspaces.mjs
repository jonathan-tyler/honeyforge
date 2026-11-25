import { existsSync, readFileSync, readdirSync, realpathSync } from "node:fs";
import path from "node:path";
import ts from "typescript";

export function json(filename) {
  return JSON.parse(readFileSync(filename, "utf8"));
}

export function projects(root) {
  const physicalRoot = realpathSync(root);

  function packages(kind) {
    const directory = path.join(physicalRoot, kind);

    return existsSync(directory)
      ? readdirSync(directory, { withFileTypes: true })
          .filter(
            (entry) =>
              entry.isDirectory() &&
              existsSync(path.join(directory, entry.name, "package.json")),
          )
          .map((entry) => {
            const folder = realpathSync(path.join(directory, entry.name));

            return {
              folder,
              capability: entry.name,
              manifest: json(path.join(folder, "package.json")),
            };
          })
      : [];
  }

  return {
    root: physicalRoot,
    manifest: json(path.join(root, "package.json")),
    components: packages("components"),
    apps: packages("apps"),
  };
}

export function compilerConfig(filename) {
  const result = ts.readConfigFile(filename, ts.sys.readFile);

  if (result.error) {
    throw new Error(
      ts.flattenDiagnosticMessageText(result.error.messageText, "\n"),
    );
  }

  const parsed = ts.parseJsonConfigFileContent(
    result.config,
    ts.sys,
    path.dirname(filename),
  );

  if (parsed.errors.some((error) => error.code !== 18003)) {
    throw new Error(
      parsed.errors
        .map((error) =>
          ts.flattenDiagnosticMessageText(error.messageText, "\n"),
        )
        .join("\n"),
    );
  }

  return parsed;
}

export function within(filename, directory) {
  const relative = path.relative(directory, filename);

  return (
    relative === "" ||
    (!relative.startsWith(`..${path.sep}`) &&
      relative !== ".." &&
      !path.isAbsolute(relative))
  );
}
