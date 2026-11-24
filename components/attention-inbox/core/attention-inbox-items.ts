export interface AttentionInboxItem {
  readonly id: string;
  readonly group: { readonly id: string; readonly label: string };
  readonly kind: "question" | "approval" | "review" | "action" | "notice";
  readonly description: string;
  readonly receivedAt: number;
  readonly source?: string;
  readonly context?: string;
}

export type AttentionInboxImportance = "high" | "medium" | "low";

export interface AttentionInboxEntry extends AttentionInboxItem {
  readonly importance: AttentionInboxImportance;
  readonly seen: boolean;
  readonly actioned: boolean;
}

export interface AttentionInboxItems {
  /** Delivers an initial snapshot synchronously, then complete replacement snapshots. */
  observe(
    listener: (items: readonly AttentionInboxEntry[]) => void,
  ): () => void;
  /** Records a deliberate visit, never an automatic selection or presentation change. */
  visit(id: string): void;
  /** Reverses session-local bookkeeping without changing seen or signaling a publisher. */
  toggleActioned(id: string): void;
  /** Sets session-local importance for an observed group, including its future items. */
  setGroupImportance(
    groupId: string,
    importance: AttentionInboxImportance,
  ): void;
}

export interface AttentionInboxSource {
  observe(listener: (items: readonly AttentionInboxItem[]) => void): () => void;
  dispose(): void;
}
