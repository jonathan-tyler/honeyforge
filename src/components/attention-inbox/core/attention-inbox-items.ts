export interface AttentionInboxItem {
  readonly id: string;
  readonly group: { readonly id: string; readonly label: string };
  readonly kind: "question" | "approval" | "review" | "action" | "notice";
  readonly description: string;
  readonly receivedAt: number;
  readonly source?: string;
  readonly context?: string;
}

export interface AttentionInboxItems {
  /** Delivers an initial snapshot synchronously, then complete replacement snapshots. */
  observe(listener: (items: readonly AttentionInboxItem[]) => void): () => void;
}

export interface AttentionInboxSource {
  observe(listener: (items: readonly AttentionInboxItem[]) => void): () => void;
  dispose(): void;
}
