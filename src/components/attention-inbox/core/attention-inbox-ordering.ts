import type { AttentionInboxEntry } from "./attention-inbox-items.js";

const importanceOrder = { high: 0, medium: 1, low: 2 } as const;

/** Inbox-owned ordering policy; providers and presentation never rank items. */
export function compareAttentionInboxEntries(
  left: AttentionInboxEntry,
  right: AttentionInboxEntry,
): number {
  return (
    importanceOrder[left.importance] - importanceOrder[right.importance] ||
    left.receivedAt - right.receivedAt ||
    (left.id < right.id ? -1 : left.id > right.id ? 1 : 0)
  );
}
