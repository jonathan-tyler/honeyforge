import type {
  AttentionInboxComponent,
  AttentionInboxEntry,
} from "@honeyforge/attention-inbox-component";
import {
  createCliRenderer,
  dim,
  StyledText,
  t,
  TextRenderable,
} from "@opentui/core";
import stringWidth from "string-width";

const kindSymbols = {
  question: "?",
  approval: "◇",
  review: "≡",
  action: "!",
  notice: "·",
} as const;
const graphemes = new Intl.Segmenter(undefined, { granularity: "grapheme" });

function displayText(text: string): string {
  return Array.from(text, (character) => {
    const code = character.codePointAt(0)!;

    return code < 32 || (code >= 127 && code < 160)
      ? `\\u{${code.toString(16)}}`
      : character;
  }).join("");
}

function fit(text: string, width: number): string {
  if (width <= 0) {
    return "";
  }

  const safe = displayText(text);
  let result = "";
  const limit = stringWidth(safe) <= width ? width : width - 1;

  for (const { segment } of graphemes.segment(safe)) {
    if (stringWidth(result + segment) > limit) {
      break;
    }

    result += segment;
  }

  if (stringWidth(safe) > width) {
    result += "…";
  }

  return result + " ".repeat(Math.max(0, width - stringWidth(result)));
}

function wrap(text: string, width: number): string[] {
  const lines: string[] = [];

  for (const paragraph of text.split("\n")) {
    let line = "";

    for (const { segment } of graphemes.segment(displayText(paragraph))) {
      if (stringWidth(line + segment) > width && line) {
        lines.push(line);
        line = "";
      }

      line += segment;
    }

    lines.push(line);
  }

  return lines;
}

function details(
  item: AttentionInboxEntry | undefined,
  width: number,
): string[] {
  if (!item) {
    return ["No item selected."];
  }

  return [
    `Item: ${item.id}`,
    `Group: ${item.group.label}`,
    `Group identity: ${item.group.id}`,
    `Group importance: ${item.importance} (session only)`,
    `Kind: ${kindSymbols[item.kind]} ${item.kind}`,
    `Receipt: ${item.receivedAt}`,
    `Seen: ${item.seen ? "yes" : "no"} | Actioned: ${item.actioned ? "yes" : "no"} (session only)`,
    "",
    `Description: ${item.description}`,
    "",
    `Source: ${item.source ?? "(not supplied)"}`,
    "",
    `Context (display only): ${item.context ?? "(not supplied)"}`,
  ].flatMap((line) => wrap(line, width));
}

export async function runAttentionInboxTerminal(
  attentionInbox: AttentionInboxComponent,
  previewLabel: string,
): Promise<void> {
  const renderer = await createCliRenderer({
    exitOnCtrlC: true,
    exitSignals: ["SIGINT", "SIGTERM", "SIGHUP"],
    useMouse: false,
    consoleMode: "disabled",
  });

  const screen = new TextRenderable(renderer, {
    id: "attention-inbox",
    content: "honeyforge",
    left: 0,
    top: 0,
    wrapMode: "none",
  });
  let items: readonly AttentionInboxEntry[] = [];
  let visibleItems: readonly AttentionInboxEntry[] = [];
  let hideActioned = false;
  let selectedId: string | undefined;
  let reading = false;
  let scroll = 0;
  let detailLineCount = 0;
  let bodyHeight = 1;

  renderer.root.add(screen);

  function refreshSelection(): void {
    visibleItems = hideActioned
      ? items.filter((item) => !item.actioned)
      : items;

    if (!visibleItems.some((item) => item.id === selectedId)) {
      selectedId = visibleItems[0]?.id;
      scroll = 0;
    }
  }

  function paint(): void {
    const width = Math.max(1, renderer.width);
    const height = Math.max(1, renderer.height);

    screen.width = width;
    screen.height = height;

    if (width < 24 || height < 7) {
      screen.content = fit("Enlarge terminal; q quits", width);
      return;
    }

    const wide = width >= 100;
    const listWidth = wide ? Math.floor((width - 3) * 0.46) : width;
    const detailWidth = wide ? width - listWidth - 3 : width;
    const selectedIndex = visibleItems.findIndex(
      (item) => item.id === selectedId,
    );

    const detailLines = details(visibleItems[selectedIndex], detailWidth);

    bodyHeight = height - 5;
    detailLineCount = detailLines.length;
    scroll = Math.min(scroll, Math.max(0, detailLineCount - bodyHeight));

    const start = Math.max(
      0,
      Math.min(
        selectedIndex - bodyHeight + 1,
        visibleItems.length - bodyHeight,
      ),
    );

    const rows = visibleItems.slice(start, start + bodyHeight);
    const listLines = rows.map((item) => {
      const marker = `[${item.seen ? "s" : "u"}${item.actioned ? "A" : "-"}]`;
      const content = `${marker} [${item.importance}] ${item.group.label} ${kindSymbols[item.kind]} ${item.description}`;

      return `${item.id === selectedId ? ">" : " "} ❬ ${fit(content, listWidth - 6)} ❭`;
    });

    if (visibleItems.length === 0) {
      listLines.push(
        items.length
          ? "All hidden; f shows actioned."
          : "Inbox empty — no synthetic items.",
      );
    }

    const body = Array.from({ length: bodyHeight }, (_, row) => {
      const detail = detailLines[scroll + row] ?? "";
      const list = fit(listLines[row] ?? "", listWidth);
      const styledList = rows[row]?.actioned ? dim(list) : list;

      return wide
        ? t`${styledList} │ ${fit(detail, detailWidth)}\n`
        : reading
          ? t`${fit(detail, width)}\n`
          : t`${styledList}\n`;
    });

    const header = [
      fit(`honeyforge / ${previewLabel}`, width),
      fit(
        `${visibleItems.length} items | ${reading ? "Details" : "List"} | selected: ${selectedId ?? "none"} | ${wide ? "side by side" : "compact"} | ${hideActioned ? "hidden" : "shown"}`,
        width,
      ),
      fit(
        width < 40
          ? "j/k Enter Esc x f q"
          : width < 60
            ? "j/k Enter read Esc x f q: quit"
            : `j/k ↑/↓: ${reading ? "scroll" : "select"} | Enter read | Esc list | q: quit`,
        width,
      ),
    ].join("\n");

    const footer = [
      fit(
        `g/G: first/last | Ctrl-d/u: page | details ${scroll + 1}-${Math.min(scroll + bodyHeight, detailLineCount)}/${detailLineCount}`,
        width,
      ),
      fit(
        width < 60
          ? "1:high 2:medium 3:low"
          : "1:high 2:medium 3:low | x: actioned | f: hide/show | u unseen s seen A actioned",
        width,
      ),
    ].join("\n");

    screen.content = new StyledText([
      ...t`${header}\n`.chunks,
      ...body.flatMap((line) => line.chunks),
      ...t`${footer}`.chunks,
    ]);
  }

  const unsubscribe = attentionInbox.items.observe((snapshot) => {
    items = snapshot;

    refreshSelection();
    paint();
  });

  renderer.on("resize", paint);
  renderer.keyInput.on("keypress", (key) => {
    if (key.name === "q" && !key.ctrl && !key.meta) {
      renderer.destroy();
      return;
    }

    if (["1", "2", "3"].includes(key.name) && !key.ctrl && !key.meta) {
      const selected = visibleItems.find((item) => item.id === selectedId);

      if (selected) {
        attentionInbox.items.setGroupImportance(
          selected.group.id,
          key.name === "1" ? "high" : key.name === "2" ? "medium" : "low",
        );
      }
    } else if (key.name === "f" && !key.ctrl && !key.meta) {
      hideActioned = !hideActioned;
      refreshSelection();
    } else if (key.name === "x" && !key.ctrl && !key.meta) {
      if (selectedId) {
        attentionInbox.items.toggleActioned(selectedId);
      }
    } else if (key.name === "escape") {
      reading = false;
    } else if (key.name === "return") {
      reading = true;

      if (selectedId) {
        attentionInbox.items.visit(selectedId);
      }
    } else {
      const last = key.name === "g" && key.shift;
      const first = key.name === "g" && !key.shift;
      const pageDown =
        key.name === "pagedown" || (key.name === "d" && key.ctrl);
      const pageUp = key.name === "pageup" || (key.name === "u" && key.ctrl);
      const down = key.name === "j" || key.name === "down";
      const up = key.name === "k" || key.name === "up";
      const delta = pageDown
        ? bodyHeight
        : pageUp
          ? -bodyHeight
          : down
            ? 1
            : up
              ? -1
              : 0;

      if (!(first || last || pageDown || pageUp || down || up)) {
        return;
      }

      if (reading) {
        scroll = Math.max(
          0,
          Math.min(
            first ? 0 : last ? detailLineCount : scroll + delta,
            detailLineCount - bodyHeight,
          ),
        );

        if (selectedId) {
          attentionInbox.items.visit(selectedId);
        }
      } else {
        const index = visibleItems.findIndex((item) => item.id === selectedId);
        const next = Math.max(
          0,
          Math.min(
            first ? 0 : last ? visibleItems.length - 1 : index + delta,
            visibleItems.length - 1,
          ),
        );

        if (visibleItems[next]?.id !== selectedId) {
          selectedId = visibleItems[next]?.id;
          scroll = 0;
        }

        if (selectedId) {
          attentionInbox.items.visit(selectedId);
        }
      }
    }

    paint();
  });

  try {
    await renderer.closed;
  } finally {
    unsubscribe();
    renderer.off("resize", paint);
    renderer.destroy();
  }
}
