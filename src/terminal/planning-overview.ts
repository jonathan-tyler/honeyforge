import type {
  PlanningNode,
  PlanningOverviewComponent,
  PlanningReadOutcome,
} from "@honeyforge/planning-overview";
import { createCliRenderer, TextRenderable } from "@opentui/core";
import stringWidth from "string-width";

const graphemes = new Intl.Segmenter(undefined, { granularity: "grapheme" });

function safeText(text: string): string {
  return Array.from(text, (character) => {
    const code = character.codePointAt(0)!;

    return code < 32 ||
      (code >= 127 && code < 160) ||
      (code >= 0x202a && code <= 0x202e) ||
      (code >= 0x2066 && code <= 0x2069)
      ? `\\u{${code.toString(16)}}`
      : character;
  }).join("");
}

function fit(text: string, width: number): string {
  const safe = safeText(text);
  const clipped = stringWidth(safe) > width;
  let result = "";

  for (const { segment } of graphemes.segment(safe)) {
    if (stringWidth(result + segment) > width - (clipped ? 1 : 0)) {
      break;
    }

    result += segment;
  }

  if (clipped) {
    result += "…";
  }

  return result + " ".repeat(Math.max(0, width - stringWidth(result)));
}

function wrap(text: string, width: number): string[] {
  const lines: string[] = [];
  let line = "";

  for (const { segment } of graphemes.segment(safeText(text))) {
    if (stringWidth(line + segment) > width && line) {
      lines.push(line);
      line = "";
    }

    line += segment;
  }

  lines.push(line);
  return lines;
}

interface OutlineRow {
  readonly node: PlanningNode;
  readonly depth: number;
  readonly parent?: string;
}

function details(
  observation: PlanningReadOutcome,
  node: PlanningNode | undefined,
): string[] {
  const source = [`Source: ${observation.source}`];

  if (observation.state === "error") {
    return [
      ...source,
      `Load failed: ${observation.diagnostic}`,
      "No records loaded. Relaunch to read again.",
    ];
  }

  return [
    ...(node
      ? [
          `ID: ${node.id}`,
          `Name: ${node.name}`,
          `Status: ${node.status}`,
          `Locator: ${node.locator}`,
          `Scoped identity: ${node.identity}`,
        ]
      : ["Source empty — no recognized records."]),
    ...source,
    `Observed: ${observation.observedAt}`,
    "Best-effort initial observation, not record modification time. No automatic refresh.",
    "Containment only, not dependency, priority, or execution order. Read-only; paths are display only.",
  ];
}

export async function runPlanningOverviewTerminal(
  planning: PlanningOverviewComponent,
): Promise<void> {
  const observation = await planning.read();
  const roots = observation.state === "ready" ? observation.roots : [];
  const expanded = new Set(roots.map((node) => node.identity));
  const renderer = await createCliRenderer({
    exitOnCtrlC: true,
    exitSignals: ["SIGINT", "SIGTERM", "SIGHUP"],
    useMouse: false,
    consoleMode: "disabled",
  });
  const screen = new TextRenderable(renderer, {
    id: "planning-overview",
    left: 0,
    top: 0,
    wrapMode: "none",
    content: "honeyforge / planning",
  });
  let selectedIdentity = roots[0]?.identity;
  let reading = false;
  let scroll = 0;
  let bodyHeight = 1;
  let detailLineCount = 0;

  renderer.root.add(screen);

  function rows(): OutlineRow[] {
    const result: OutlineRow[] = [];
    const append = (
      nodes: readonly PlanningNode[],
      depth: number,
      parent?: string,
    ): void => {
      for (const node of nodes) {
        result.push({ node, depth, parent });

        if (expanded.has(node.identity)) {
          append(node.children, depth + 1, node.identity);
        }
      }
    };

    append(roots, 0);
    return result;
  }

  function paint(): void {
    const width = Math.max(1, renderer.width);
    const height = Math.max(1, renderer.height);

    screen.width = width;
    screen.height = height;

    if (width < 24 || height < 8) {
      screen.content = fit("Enlarge terminal; q quits", width);
      return;
    }

    const outline = rows();
    const index = outline.findIndex(
      (row) => row.node.identity === selectedIdentity,
    );
    const detailLines = details(observation, outline[index]?.node).flatMap(
      (line) => wrap(line, width),
    );

    bodyHeight = height - 6;
    detailLineCount = detailLines.length;
    scroll = Math.max(0, Math.min(scroll, detailLineCount - bodyHeight));

    const statusWidth = Math.min(24, Math.max(10, Math.floor(width * 0.24)));
    const idWidth = 7;
    const nameWidth = width - idWidth - statusWidth - 2;
    const start = Math.max(
      0,
      Math.min(index - bodyHeight + 1, outline.length - bodyHeight),
    );
    const listLines = outline
      .slice(start, start + bodyHeight)
      .map(({ node, depth }) => {
        const branch = node.children.length
          ? expanded.has(node.identity)
            ? "▾"
            : "▸"
          : "·";

        return `${fit(`${node.identity === selectedIdentity ? ">" : " "} ${node.id}`, idWidth)} ${fit(`${"  ".repeat(depth)}${branch} ${node.name}`, nameWidth)} ${fit(node.status, statusWidth)}`;
      });

    if (outline.length === 0) {
      listLines.push(
        observation.state === "error"
          ? `Load failed: ${observation.diagnostic}`
          : "Source empty — no recognized records.",
      );
    }

    const state =
      observation.state === "error"
        ? "Load failed / no records"
        : `${outline.length} visible records / ${roots.length ? "ready" : "Source empty"}`;
    const body = Array.from({ length: bodyHeight }, (_, row) =>
      fit(
        reading ? (detailLines[scroll + row] ?? "") : (listLines[row] ?? ""),
        width,
      ),
    );

    screen.content = [
      fit(
        `honeyforge / planning / ${state} / ${reading ? "Details" : "Outline"}`,
        width,
      ),
      fit(`Source: ${observation.source}`, width),
      fit(
        observation.state === "ready"
          ? `Observed: ${observation.observedAt} / initial read only`
          : "Initial read failed; Enter for diagnostic; relaunch to read again",
        width,
      ),
      fit(
        reading
          ? "Details — paths are display only"
          : `${fit("ID", idWidth)} ${fit("Name", nameWidth)} ${fit("Status", statusWidth)}`,
        width,
      ),
      ...body,
      fit(
        width < 60
          ? "j/k h/l Enter Esc q: quit"
          : `j/k ↑/↓ ${reading ? "scroll" : "select"} | h/← parent/collapse | l/→ expand/child | Enter read | Esc outline | q: quit`,
        width,
      ),
      fit(
        `g/G first/last | Ctrl-d/u page | details ${scroll + 1}-${Math.min(scroll + bodyHeight, detailLineCount)}/${detailLineCount}`,
        width,
      ),
    ].join("\n");
  }

  renderer.on("resize", paint);
  renderer.keyInput.on("keypress", (key) => {
    if (key.name === "q" && !key.ctrl && !key.meta) {
      renderer.destroy();
      return;
    }

    const outline = rows();
    const index = outline.findIndex(
      (row) => row.node.identity === selectedIdentity,
    );
    const selected = outline[index];
    const first = key.name === "g" && !key.shift;
    const last = key.name === "g" && key.shift;
    const delta =
      key.name === "pagedown" || (key.ctrl && key.name === "d")
        ? bodyHeight
        : key.name === "pageup" || (key.ctrl && key.name === "u")
          ? -bodyHeight
          : key.name === "j" || key.name === "down"
            ? 1
            : key.name === "k" || key.name === "up"
              ? -1
              : 0;

    if (key.name === "escape") {
      reading = false;
    } else if (key.name === "return") {
      reading = true;
    } else if (reading) {
      scroll = Math.max(
        0,
        Math.min(
          first ? 0 : last ? detailLineCount : scroll + delta,
          detailLineCount - bodyHeight,
        ),
      );
    } else if (selected) {
      if (key.name === "l" || key.name === "right") {
        if (selected.node.children.length) {
          if (expanded.has(selected.node.identity)) {
            selectedIdentity = selected.node.children[0].identity;
          } else {
            expanded.add(selected.node.identity);
          }
        }
      } else if (key.name === "h" || key.name === "left") {
        if (
          selected.node.children.length &&
          expanded.has(selected.node.identity)
        ) {
          expanded.delete(selected.node.identity);
        } else if (selected.parent) {
          selectedIdentity = selected.parent;
        }
      } else {
        selectedIdentity =
          outline[
            Math.max(
              0,
              Math.min(
                first ? 0 : last ? outline.length - 1 : index + delta,
                outline.length - 1,
              ),
            )
          ]?.node.identity;
      }

      scroll = 0;
    }

    paint();
  });

  try {
    paint();
    await renderer.closed;
  } finally {
    renderer.off("resize", paint);
    renderer.destroy();
  }
}
