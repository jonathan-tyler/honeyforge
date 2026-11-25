import type { AttentionInboxComponent } from "../attention-inbox-component.js";
import type {
  AttentionInboxEntry,
  AttentionInboxImportance,
  AttentionInboxItem,
  AttentionInboxItems,
  AttentionInboxSource,
} from "./attention-inbox-items.js";
import { compareAttentionInboxEntries } from "./attention-inbox-ordering.js";

export class AttentionInboxComponentApplication implements AttentionInboxComponent {
  readonly items: AttentionInboxItems;
  private readonly seen = new Set<string>();
  private readonly actioned = new Set<string>();
  private readonly groupImportance = new Map<
    string,
    AttentionInboxImportance
  >();

  private readonly listeners = new Set<
    (items: readonly AttentionInboxEntry[]) => void
  >();

  private snapshot: readonly AttentionInboxEntry[] = Object.freeze([]);
  private unsubscribe?: () => void;
  private disposed = false;

  constructor(private readonly source: AttentionInboxSource) {
    this.items = {
      observe: (listener) => {
        this.initialize();
        this.listeners.add(listener);
        listener(this.snapshot);

        return () => {
          this.listeners.delete(listener);
        };
      },
      visit: (id) => {
        this.initialize();

        if (
          !this.snapshot.some((item) => item.id === id) ||
          this.seen.has(id)
        ) {
          return;
        }

        this.seen.add(id);
        this.publish(this.snapshot);
      },
      toggleActioned: (id) => {
        this.initialize();

        if (!this.snapshot.some((item) => item.id === id)) {
          return;
        }

        if (this.actioned.has(id)) {
          this.actioned.delete(id);
        } else {
          this.actioned.add(id);
        }

        this.publish(this.snapshot);
      },
      setGroupImportance: (groupId, importance) => {
        this.initialize();

        if (
          !this.snapshot.some((item) => item.group.id === groupId) ||
          (this.groupImportance.get(groupId) ?? "medium") === importance
        ) {
          return;
        }

        this.groupImportance.set(groupId, importance);
        this.publish(this.snapshot);
      },
    };
  }

  private initialize(): void {
    if (this.disposed) {
      throw new Error("Attention inbox is disposed");
    }

    this.unsubscribe ??= this.source.observe((items) => this.publish(items));
  }

  private publish(items: readonly AttentionInboxItem[]): void {
    const snapshot = items.map((item) =>
      Object.freeze({
        ...item,
        group: Object.freeze({ ...item.group }),
        importance: this.groupImportance.get(item.group.id) ?? "medium",
        seen: this.seen.has(item.id),
        actioned: this.actioned.has(item.id),
      }),
    );

    snapshot.sort(compareAttentionInboxEntries);
    this.snapshot = Object.freeze(snapshot);

    for (const listener of this.listeners) {
      listener(this.snapshot);
    }
  }

  dispose(): void {
    this.disposed = true;
    this.unsubscribe?.();
    this.listeners.clear();
    this.source.dispose();
  }
}
