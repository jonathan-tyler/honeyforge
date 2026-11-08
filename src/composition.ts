import { runTerminalSmoke } from "./terminal/smoke.js";

export async function run(): Promise<void> {
  await runTerminalSmoke();
}
