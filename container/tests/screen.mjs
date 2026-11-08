import headless from "@xterm/headless";

const { Terminal } = headless;
const chunks = [];

for await (const chunk of process.stdin) {
  chunks.push(chunk);
}

const input = JSON.parse(Buffer.concat(chunks).toString("utf8"));
const terminal = new Terminal({ cols: 80, rows: 24, allowProposedApi: true });
let cursorVisible = true;

for (const [final, value] of [
  ["h", true],
  ["l", false],
]) {
  terminal.parser.registerCsiHandler({ prefix: "?", final }, (params) => {
    if (params.includes(25)) {
      cursorVisible = value;
    }

    return false;
  });
}

for (const event of input) {
  if (event.resize) {
    terminal.resize(event.resize[0], event.resize[1]);
  } else {
    await new Promise((resolve) =>
      terminal.write(Buffer.from(event.data, "base64"), resolve),
    );
  }
}

const buffer = terminal.buffer.active;
const lines = Array.from(
  { length: terminal.rows },
  (_, row) =>
    buffer.getLine(buffer.viewportY + row)?.translateToString(true) ?? "",
);

console.log(
  JSON.stringify({
    lines,
    buffer: buffer.type,
    cursorVisible,
    modes: terminal.modes,
  }),
);
terminal.dispose();
