import { createFakeAttentionInboxComponent } from "@honeyforge/attention-inbox/component-factories";
import { runAttentionInboxTerminal } from "./terminal/attention-inbox.js";

export function createPreview(args: readonly string[]) {
  const scenario = args.length === 0 ? "initial" : args[1];

  if (
    (args.length !== 0 && (args.length !== 2 || args[0] !== "--scenario")) ||
    (scenario !== "initial" && scenario !== "empty" && scenario !== "live")
  ) {
    throw new Error("Usage: npm start -- [--scenario initial|empty|live]");
  }

  return {
    attentionInbox: createFakeAttentionInboxComponent({ scenario }),
    label: `FAKE / ${scenario} / reset on launch`,
  };
}

export async function run(): Promise<void> {
  const preview = createPreview(process.argv.slice(2));

  try {
    await runAttentionInboxTerminal(preview.attentionInbox, preview.label);
  } finally {
    preview.attentionInbox.dispose();
  }
}
