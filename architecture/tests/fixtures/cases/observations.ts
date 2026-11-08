export interface SampleComponent {
  readonly items: SampleItems;
  dispose(): void;
}

export interface SampleItems {
  observe(listener: (items: readonly SampleItem[]) => void): () => void;
}

export interface SampleItem {
  readonly id: string;
  readonly group: { readonly id: string; readonly label: string };
  readonly kind: "question" | "approval" | "review" | "action" | "notice";
  readonly receivedAt: number;
  readonly description: string;
  readonly source?: string;
  readonly context?: string;
}
