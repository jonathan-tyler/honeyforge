import { createFakeAttentionInboxComponent } from "@honeyforge/attention-inbox/component-factories";
import { createLocalWorkflowPlanningOverviewComponent } from "@honeyforge/planning-overview/component-factories";
import { resolve } from "node:path";
import { runAttentionInboxTerminal } from "./terminal/attention-inbox.js";
import { runPlanningOverviewTerminal } from "./terminal/planning-overview.js";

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

  if (application.view === "planning") {
    await runPlanningOverviewTerminal(application.planning);
    return;
  }

  const preview = application.preview;

  try {
    await runAttentionInboxTerminal(preview.attentionInbox, preview.label);
  } finally {
    preview.attentionInbox.dispose();
  }
}

export function createApplication(
  args: readonly string[],
  cwd = process.cwd(),
) {
  const options = new Map<string, string>();

  for (let index = 0; index < args.length; index += 2) {
    const key = args[index];
    const value = args[index + 1];

    if (
      !["--view", "--planning-source", "--scenario"].includes(key) ||
      !value ||
      value.startsWith("--") ||
      options.has(key)
    ) {
      throw new Error(
        "Usage: [--view inbox] [--scenario initial|empty|live|importance] OR --view planning --planning-source <directory>",
      );
    }

    options.set(key, value);
  }

  const view = options.get("--view") ?? "inbox";

  if (
    view === "planning" &&
    options.has("--planning-source") &&
    !options.has("--scenario")
  ) {
    return {
      view: "planning" as const,
      planning: createLocalWorkflowPlanningOverviewComponent({
        source: resolve(cwd, options.get("--planning-source")!),
      }),
    };
  }

  if (view !== "inbox" || options.has("--planning-source")) {
    throw new Error(
      "Usage: --view planning requires --planning-source <directory> and rejects --scenario",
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
