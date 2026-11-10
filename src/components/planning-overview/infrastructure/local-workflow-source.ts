import { constants } from "node:fs";
import { open, readdir, type FileHandle } from "node:fs/promises";
import { parseDocument, isMap, isScalar } from "yaml";
import type {
  PlanningReadSource,
  PlanningRecord,
} from "../core/planning-read.js";

const productDirectory = /^prd\d{2}-[a-z0-9]+(?:-[a-z0-9]+)*$/;
const mapDirectory = /^map\d{2}-[a-z0-9]+(?:-[a-z0-9]+)*$/;
const ticketDirectory = /^tkt\d{2}-[a-z0-9]+(?:-[a-z0-9]+)*$/;
const ticketFile = /^tkt\d{2}-[a-z0-9]+(?:-[a-z0-9]+)*\.md$/;
const assignmentFile = /^(?:asn|usr)\d{2}-[a-z0-9]+(?:-[a-z0-9]+)*\.md$/;
const decisionFile = /^dec\d{2}-[a-z0-9]+(?:-[a-z0-9]+)*\.md$/;

function failure(locator: string, reason: string): Error {
  return new Error(`${reason}: ${locator || "."}`);
}

function fileCode(error: unknown): string {
  return error &&
    typeof error === "object" &&
    "code" in error &&
    typeof error.code === "string"
    ? error.code
    : "read failure";
}

// Holding directory descriptors prevents a concurrent rename/symlink swap from redirecting descent.
class SourceDirectory {
  constructor(
    readonly handle: FileHandle,
    readonly locator: string,
  ) {}

  private childPath(name: string): string {
    return `/proc/self/fd/${this.handle.fd}/${name}`;
  }

  location(name: string): string {
    return this.locator ? `${this.locator}/${name}` : name;
  }

  async names(pattern: RegExp): Promise<string[]> {
    try {
      return (await readdir(`/proc/self/fd/${this.handle.fd}`))
        .filter((name) => pattern.test(name))
        .sort();
    } catch (error) {
      throw failure(this.locator, `Cannot list directory (${fileCode(error)})`);
    }
  }

  async directory(
    name: string,
    optional = false,
  ): Promise<SourceDirectory | undefined> {
    try {
      const handle = await open(
        this.childPath(name),
        constants.O_RDONLY | constants.O_DIRECTORY | constants.O_NOFOLLOW,
      );

      return new SourceDirectory(handle, this.location(name));
    } catch (error) {
      if (optional && fileCode(error) === "ENOENT") {
        return undefined;
      }

      throw failure(
        this.location(name),
        `Cannot open directory; symlinks forbidden (${fileCode(error)})`,
      );
    }
  }

  async document(name: string): Promise<string> {
    let handle: FileHandle | undefined;

    try {
      handle = await open(
        this.childPath(name),
        constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK,
      );

      if (!(await handle.stat()).isFile()) {
        throw failure(this.location(name), "Expected regular document");
      }

      return new TextDecoder("utf-8", { fatal: true }).decode(
        await handle.readFile(),
      );
    } catch (error) {
      throw failure(
        this.location(name),
        `Cannot read regular document; symlinks forbidden (${fileCode(error)})`,
      );
    } finally {
      await handle?.close();
    }
  }
}

function parseRecord(
  text: string,
  locator: string,
  parentLocator?: string,
): PlanningRecord {
  const filename = locator.split("/").at(-1)!;
  const id = filename.slice(0, 5);
  let body = text.replace(/^\uFEFF/, "");
  let title: string | undefined;
  let status: string | null = null;

  if (/^---\s*\r?\n/.test(body)) {
    const lines = body.split(/\r?\n/);
    const end = lines.findIndex(
      (line, index) => index > 0 && /^(?:---|\.\.\.)\s*$/.test(line),
    );

    if (end < 0) {
      throw failure(locator, "Unclosed YAML metadata");
    }

    const document = parseDocument(lines.slice(1, end).join("\n"), {
      schema: "core",
      logLevel: "silent",
    });

    if (
      document.errors.length ||
      (document.contents !== null && !isMap(document.contents))
    ) {
      throw failure(locator, "Malformed YAML metadata");
    }

    // Validate only observed fields, without materializing aliases or arbitrary body/config objects.
    for (const key of ["id", "title", "status"] as const) {
      if (!document.has(key)) {
        continue;
      }

      const node = document.get(key, true);

      // A syntactically empty value is missing text, unlike explicit null/boolean/number values.
      if (
        key === "status" &&
        isScalar(node) &&
        node.value === null &&
        node.source === ""
      ) {
        continue;
      }

      if (!isScalar(node) || typeof node.value !== "string") {
        throw failure(locator, `Metadata ${key} must be a scalar string`);
      }

      const value = node.value;

      if (key === "id" && value.toLowerCase() !== id) {
        throw failure(locator, "Explicit ID disagrees with filename");
      } else if (key === "title" && value.trim()) {
        title = value;
      } else if (key === "status") {
        status = value;
      }
    }

    body = lines.slice(end + 1).join("\n");
  }

  const heading = /^#\s+(.+?)\s*#*\s*$/m.exec(body)?.[1];
  const headingName = heading
    ?.replace(new RegExp(`^${id}(?=$|\\s|[:—–-])\\s*[:—–-]?\\s*`, "i"), "")
    .trim();
  const name =
    title ?? (headingName || filename.slice(6, -3).replaceAll("-", " "));

  return { id, name, status, locator, parentLocator };
}

export class LocalWorkflowSource implements PlanningReadSource {
  constructor(private readonly source: string) {}

  async read(): Promise<readonly PlanningRecord[]> {
    let root: SourceDirectory;

    try {
      root = new SourceDirectory(
        await open(this.source, constants.O_RDONLY | constants.O_DIRECTORY),
        "",
      );
    } catch (error) {
      throw failure(".", `Cannot open selected source (${fileCode(error)})`);
    }

    const records: PlanningRecord[] = [];
    const add = async (
      directory: SourceDirectory,
      filename: string,
      parent?: string,
    ): Promise<PlanningRecord> => {
      const locator = directory.location(filename);
      const record = parseRecord(
        await directory.document(filename),
        locator,
        parent,
      );

      records.push(record);
      return record;
    };

    const visit = async (
      parent: SourceDirectory,
      name: string,
      optional: boolean,
      work: (directory: SourceDirectory) => Promise<void>,
    ): Promise<void> => {
      const directory = await parent.directory(name, optional);

      if (directory) {
        try {
          await work(directory);
        } finally {
          await directory.handle.close();
        }
      }
    };

    try {
      await visit(root, "deliverables", true, async (deliverables) => {
        for (const name of await deliverables.names(productDirectory)) {
          await visit(deliverables, name, false, async (product) => {
            const parent = await add(product, `${name}.md`);
            const tickets = new Map<string, string>();

            await visit(product, "tickets", true, async (directory) => {
              for (const filename of await directory.names(ticketFile)) {
                const ticket = await add(directory, filename, parent.locator);

                tickets.set(ticket.id, ticket.locator);
              }
            });
            await visit(product, "assignments", true, async (assignments) => {
              for (const ticketName of await assignments.names(
                ticketDirectory,
              )) {
                await visit(
                  assignments,
                  ticketName,
                  false,
                  async (directory) => {
                    for (const filename of await directory.names(
                      assignmentFile,
                    )) {
                      const parentLocator = tickets.get(ticketName.slice(0, 5));

                      if (!parentLocator) {
                        throw failure(
                          directory.location(filename),
                          "Missing canonical ticket parent",
                        );
                      }

                      await add(directory, filename, parentLocator);
                    }
                  },
                );
              }
            });
          });
        }
      });
      await visit(root, "wayfinding", true, async (wayfinding) => {
        for (const name of await wayfinding.names(mapDirectory)) {
          await visit(wayfinding, name, false, async (map) => {
            const parent = await add(map, `${name}.md`);

            await visit(map, "decisions", true, async (directory) => {
              for (const filename of await directory.names(decisionFile)) {
                await add(directory, filename, parent.locator);
              }
            });
          });
        }
      });

      return records;
    } finally {
      await root.handle.close();
    }
  }
}
