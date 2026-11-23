import type { AttentionInboxComponent } from "./attention-inbox-client-component.js";
import { DefaultAttentionInbox } from "./core/attention-inbox.js";
import { FakeAttentionInboxSource } from "./infrastructure/fake-attention-inbox-source.js";

export interface CreateFakeAttentionInboxComponentOptions {
  readonly scenario: "initial" | "empty" | "live" | "importance";
}

export function createFakeAttentionInboxComponent(
  options: CreateFakeAttentionInboxComponentOptions,
): AttentionInboxComponent {
  return new DefaultAttentionInbox(
    new FakeAttentionInboxSource(options.scenario),
  );
}
