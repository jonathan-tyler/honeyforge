import { createFakeAttentionInboxComponent } from "@honeyforge/attention-inbox-component/component-factories";

export function createPreview(args: readonly string[]) {
  const scenario = args.length === 0 ? "initial" : args[1];

  if (
    (args.length !== 0 && (args.length !== 2 || args[0] !== "--scenario")) ||
    (scenario !== "initial" &&
      scenario !== "empty" &&
      scenario !== "live" &&
      scenario !== "importance")
  ) {
    throw new Error(
      "Usage: npm start -- [--scenario initial|empty|live|importance]",
    );
  }

  return {
    attentionInbox: createFakeAttentionInboxComponent({ scenario }),
    label: `FAKE / ${scenario} / reset on launch`,
  };
}

export async function run(): Promise<void> {
  const application = createApplication(process.argv.slice(2));

  const preview = application.preview;

  try {
    const { runAttentionInboxTerminal } =
      await import("./terminal/attention-inbox.js");

    await runAttentionInboxTerminal(preview.attentionInbox, preview.label);
  } finally {
    preview.attentionInbox.dispose();
  }
}

export function createApplication(args: readonly string[]) {
  if (
    args.includes("--planning-source") ||
    args.some(
      (argument, index) =>
        argument === "--view" && args[index + 1] === "planning",
    )
  ) {
    throw new Error(
      "Built-in planning is unavailable; no planning source is read. Use the fake inbox preview.",
    );
  }

  const options = new Map<string, string>();

  for (let index = 0; index < args.length; index += 2) {
    const key = args[index];
    const value = args[index + 1];

    if (
      !["--view", "--scenario"].includes(key) ||
      !value ||
      value.startsWith("--") ||
      options.has(key)
    ) {
      throw new Error(
        "Usage: [--view inbox] [--scenario initial|empty|live|importance]",
      );
    }

    options.set(key, value);
  }

  const view = options.get("--view") ?? "inbox";

  if (view !== "inbox") {
    throw new Error(
      "Usage: [--view inbox] [--scenario initial|empty|live|importance]",
    );
  }

  return {
    view: "inbox" as const,
    preview: createPreview(
      options.has("--scenario")
        ? ["--scenario", options.get("--scenario")!]
        : [],
    ),
  };
}
