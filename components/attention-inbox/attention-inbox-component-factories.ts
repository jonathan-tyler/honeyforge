import type { AttentionInboxComponent } from "./attention-inbox-component.js";
import { AttentionInboxComponentApplication } from "./core/attention-inbox-component-application.js";
import { FakeAttentionInboxSource } from "./infrastructure/fake-attention-inbox-source.js";

export interface CreateFakeAttentionInboxComponentOptions {
  readonly scenario: "initial" | "empty" | "live" | "importance";
}

export function createFakeAttentionInboxComponent(
  options: CreateFakeAttentionInboxComponentOptions,
): AttentionInboxComponent {
  return new AttentionInboxComponentApplication(
    new FakeAttentionInboxSource(options.scenario),
  );
}
