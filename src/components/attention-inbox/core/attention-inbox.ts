import type {
  AttentionInboxItem,
  AttentionInboxItems,
  AttentionInboxSource,
} from "./attention-inbox-items.js";

export class DefaultAttentionInbox {
  readonly items: AttentionInboxItems;

  constructor(private readonly source: AttentionInboxSource) {
    this.items = {
      observe: (listener) =>
        source.observe((items) => {
          const snapshot = items.map((item) =>
            Object.freeze({ ...item, group: Object.freeze({ ...item.group }) }),
          );

          snapshot.sort(
            (left, right) =>
              left.receivedAt - right.receivedAt ||
              compareIdentity(left.id, right.id),
          );
          listener(Object.freeze(snapshot));
        }),
    };
  }

  dispose(): void {
    this.source.dispose();
  }
}

function compareIdentity(
  left: AttentionInboxItem["id"],
  right: AttentionInboxItem["id"],
): number {
  return left < right ? -1 : left > right ? 1 : 0;
}
