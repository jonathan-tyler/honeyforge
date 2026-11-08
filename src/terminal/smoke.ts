import { createCliRenderer, TextRenderable } from "@opentui/core";

export async function runTerminalSmoke(): Promise<void> {
  const renderer = await createCliRenderer({
    exitOnCtrlC: true,
    exitSignals: ["SIGINT", "SIGTERM", "SIGHUP"],
    useMouse: false,
    consoleMode: "disabled",
  });

  renderer.root.add(
    new TextRenderable(renderer, {
      id: "smoke",
      content: "honeyforge\nq to quit",
      left: 0,
      top: 0,
    }),
  );

  renderer.keyInput.on("keypress", (key) => {
    if (key.name === "q" && !key.ctrl && !key.meta) {
      renderer.destroy();
    }
  });

  await renderer.closed;
}
