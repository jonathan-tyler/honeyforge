import headless from "@xterm/headless";
import unicode11 from "@xterm/addon-unicode11";

const { Terminal } = headless;
const chunks = [];

for await (const chunk of process.stdin) {
  chunks.push(chunk);
}

const input = JSON.parse(Buffer.concat(chunks).toString("utf8"));
const terminal = new Terminal({ cols: 80, rows: 24, allowProposedApi: true });

// xterm's default Unicode 6 table counts modern emoji as one cell, corrupting differential replays.
terminal.loadAddon(new unicode11.Unicode11Addon());
terminal.unicode.activeVersion = "11";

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
    buffer
      .getLine(buffer.viewportY + row)
      ?.translateToString(true, 0, terminal.cols) ?? "",
);
const detailColumn =
  terminal.cols >= 100 ? Math.floor((terminal.cols - 3) * 0.46) + 3 : 0;
const detailLines = Array.from(
  { length: terminal.rows },
  (_, row) =>
    buffer
      .getLine(buffer.viewportY + row)
      ?.translateToString(true, detailColumn, terminal.cols) ?? "",
);
const rightCaps = [];
const dimmedRows = [];

for (let row = 0; row < terminal.rows; row++) {
  const line = buffer.getLine(buffer.viewportY + row);

  if (line?.getCell(4)?.isDim()) {
    dimmedRows.push(row);
  }

  for (let column = 0; column < terminal.cols; column++) {
    if (line?.getCell(column)?.getChars() === "❭") {
      rightCaps.push(column);
    }
  }
}

console.log(
  JSON.stringify({
    lines,
    detailLines,
    rightCaps,
    dimmedRows,
    buffer: buffer.type,
    cursorVisible,
    unicodeVersion: terminal.unicode.activeVersion,
    modes: terminal.modes,
  }),
);
terminal.dispose();
