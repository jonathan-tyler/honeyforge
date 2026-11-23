import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { pathToFileURL } from "node:url";

await mkdir("tests/output", { recursive: true });
const root = await mkdtemp(path.resolve("tests/output/lsp-"));
const filename = path.join(root, "diagnostic.ts");
const uri = pathToFileURL(filename).href;
const invalid = await readFile(
  new URL("fixtures/lsp-invalid.ts", import.meta.url),
  "utf8",
);

const valid = await readFile(
  new URL("fixtures/lsp-valid.ts", import.meta.url),
  "utf8",
);

await writeFile(
  path.join(root, "tsconfig.json"),
  JSON.stringify({
    compilerOptions: { strict: true, noEmit: true },
    files: ["diagnostic.ts"],
  }),
);
await writeFile(filename, invalid);
const server = spawn("typescript-language-server", ["--stdio"], {
  stdio: ["pipe", "pipe", "pipe"],
});
const requests = new Map();
const listeners = new Set();
let sequence = 0;
let buffer = Buffer.alloc(0);
let stderr = "";

server.stderr.on("data", (chunk) => {
  stderr = (stderr + chunk.toString()).slice(-8000);
});
server.stdout.on("data", (chunk) => {
  buffer = Buffer.concat([buffer, chunk]);

  for (;;) {
    const separator = buffer.indexOf("\r\n\r\n");

    if (separator < 0) {
      return;
    }

    const length = Number(
      /Content-Length: (\d+)/i.exec(
        buffer.subarray(0, separator).toString(),
      )?.[1],
    );

    if (!Number.isSafeInteger(length) || length < 0) {
      throw new Error("Malformed LSP frame");
    }
    if (buffer.length < separator + 4 + length) {
      return;
    }

    const message = JSON.parse(
      buffer.subarray(separator + 4, separator + 4 + length),
    );
    buffer = buffer.subarray(separator + 4 + length);

    if (
      message.method === "textDocument/publishDiagnostics" ||
      message.method === "$/typescriptVersion"
    ) {
      console.log("LSP notification:", JSON.stringify(message));
    }

    if (message.id !== undefined && requests.has(message.id)) {
      requests.get(message.id)(message);
    }

    for (const listener of listeners) {
      listener(message);
    }
  }
});

function send(message) {
  const body = JSON.stringify({ jsonrpc: "2.0", ...message });
  server.stdin.write(
    `Content-Length: ${Buffer.byteLength(body)}\r\n\r\n${body}`,
  );
}

function waitFor(register, description) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(
      () => reject(new Error(`LSP timeout: ${description}\n${stderr}`)),
      30000,
    );

    register((message) => {
      clearTimeout(timer);
      resolve(message);
    });
  });
}

function request(method, params) {
  const id = ++sequence;
  const response = waitFor((resolve) => requests.set(id, resolve), method);
  send({ id, method, params });

  return response.then((message) => {
    requests.delete(id);
    assert.equal(message.error, undefined, JSON.stringify(message.error));

    return message.result;
  });
}

function diagnostics(predicate, targetUri = uri) {
  return waitFor((resolve) => {
    const listener = (message) => {
      if (
        message.method === "textDocument/publishDiagnostics" &&
        message.params.uri === targetUri &&
        predicate(message.params.diagnostics)
      ) {
        listeners.delete(listener);
        resolve(message.params.diagnostics);
      }
    };

    listeners.add(listener);
  }, "diagnostic transition");
}

const exited = new Promise((resolve, reject) => {
  server.once("error", reject);
  server.once("exit", (code, signal) => resolve({ code, signal }));
});

try {
  await request("initialize", {
    processId: process.pid,
    rootUri: pathToFileURL(root).href,
    capabilities: {
      textDocument: { publishDiagnostics: { relatedInformation: true } },
    },
    workspaceFolders: [{ uri: pathToFileURL(root).href, name: "lsp-smoke" }],
  });
  send({ method: "initialized", params: {} });
  const mismatch = diagnostics((items) =>
    items.some((item) => item.code === 2322 && item.severity === 1),
  );
  send({
    method: "textDocument/didOpen",
    params: {
      textDocument: {
        uri,
        languageId: "typescript",
        version: 1,
        text: invalid,
      },
    },
  });
  console.log("LSP mismatch:", JSON.stringify(await mismatch));

  const cleared = diagnostics((items) => items.length === 0);
  send({
    method: "textDocument/didChange",
    params: {
      textDocument: { uri, version: 2 },
      contentChanges: [{ text: valid }],
    },
  });
  console.log("LSP correction:", JSON.stringify(await cleared));

  const appFile = path.resolve("apps/honeyforge-tui/src/composition.ts");
  const appUri = pathToFileURL(appFile).href;
  const appDiagnostics = diagnostics((items) => items.length === 0, appUri);

  send({
    method: "textDocument/didOpen",
    params: {
      textDocument: {
        uri: appUri,
        languageId: "typescript",
        version: 1,
        text: await readFile(appFile, "utf8"),
      },
    },
  });
  await appDiagnostics;

  const definitions = await request("textDocument/definition", {
    textDocument: { uri: appUri },
    position: { line: 0, character: 12 },
  });

  assert.ok(
    definitions.some(
      (location) =>
        location.uri.includes(
          "components/attention-inbox-client/attention-inbox-client-component-factories.ts",
        ) ||
        location.uri.includes(
          "components/attention-inbox-client/dist/attention-inbox-client-component-factories.d.ts",
        ),
    ),
    JSON.stringify(definitions),
  );
  console.log(
    "LSP relocated app → workspace factory definition:",
    JSON.stringify(definitions),
  );

  await request("shutdown", null);
  send({ method: "exit" });
  const outcome = await Promise.race([
    exited,
    new Promise((_, reject) =>
      setTimeout(() => reject(new Error("LSP shutdown timeout")), 5000).unref(),
    ),
  ]);

  assert.deepEqual(outcome, { code: 0, signal: null });
  console.log("LSP initialize → TS2322 → clear → shutdown/exit: passed.");
} finally {
  if (server.exitCode === null) {
    server.kill("SIGKILL");
  }
  await rm(root, { recursive: true, force: true });
}
