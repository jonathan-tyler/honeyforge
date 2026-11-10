import type { AttentionInboxItems } from "./core/attention-inbox-items.js";

export interface AttentionInboxComponent {
  readonly items: AttentionInboxItems;
  dispose(): void;
}

export type {
  AttentionInboxEntry,
  AttentionInboxItem,
  AttentionInboxItems,
} from "./core/attention-inbox-items.js";
