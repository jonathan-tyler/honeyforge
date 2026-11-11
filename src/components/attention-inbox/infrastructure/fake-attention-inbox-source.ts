import type {
  AttentionInboxItem,
  AttentionInboxSource,
} from "../core/attention-inbox-items.js";

const initialItems: readonly AttentionInboxItem[] = [
  {
    id: "notice-1",
    group: { id: "garden", label: "庭園" },
    kind: "notice",
    receivedAt: 40,
    description: "Café é — 庭園: synthetic reading preview ready.",
  },
  {
    id: "review-1",
    group: { id: "studio", label: "Design studio" },
    kind: "review",
    receivedAt: 20,
    description:
      "Review the unequal column widths and the final rendering proposal.",
    source: "fake design feed",
  },
  {
    id: "approval-1",
    group: { id: "orchard-west", label: "Orchard" },
    kind: "approval",
    receivedAt: 20,
    description: "Approve the synthetic draft.",
  },
  {
    id: "action-1",
    group: { id: "studio", label: "Design studio" },
    kind: "action",
    receivedAt: 30,
    description: "Read the checklist; this preview cannot execute actions.",
    context: "Display only: /never/open/or/execute",
  },
  {
    id: "question-1",
    group: { id: "orchard-east", label: "Orchard" },
    kind: "question",
    receivedAt: 10,
    description:
      "Which reading layout preserves the complete context? " +
      "Long descriptions remain keyboard readable. ".repeat(12) +
      "DESCRIPTION-END",
    source:
      "synthetic publisher / " +
      "long Unicode source 庭園 / ".repeat(8) +
      "SOURCE-END",
    context: "/synthetic/opaque/" + "庭園-café-é/".repeat(40) + "CONTEXT-END",
  },
];

const importanceItems: readonly AttentionInboxItem[] = [
  ...initialItems,
  {
    id: "review-2",
    group: { id: "studio", label: "Design studio" },
    kind: "review",
    receivedAt: 2,
    description: "Compare numeric receipt order with the other studio items.",
  },
  {
    id: "notice-2",
    group: { id: "garden", label: "庭園" },
    kind: "notice",
    receivedAt: 20,
    description: "Equal receipt times use stable item identities.",
  },
];

export class FakeAttentionInboxSource implements AttentionInboxSource {
  private readonly listeners = new Set<
    (items: readonly AttentionInboxItem[]) => void
  >();
  private items: readonly AttentionInboxItem[];
  private timer?: ReturnType<typeof setTimeout>;
  private disposed = false;

  constructor(
    private readonly scenario: "initial" | "empty" | "live" | "importance",
  ) {
    this.items =
      scenario === "empty"
        ? []
        : scenario === "importance"
          ? importanceItems
          : initialItems;
  }

  observe(
    listener: (items: readonly AttentionInboxItem[]) => void,
  ): () => void {
    if (this.disposed) {
      throw new Error("Attention inbox is disposed");
    }

    this.listeners.add(listener);
    listener(this.items);

    if (
      (this.scenario === "live" || this.scenario === "importance") &&
      !this.timer
    ) {
      this.timer = setTimeout(
        () => {
          this.items = [
            ...this.items,
            {
              id: this.scenario === "importance" ? "arrival-2" : "arrival-1",
              group:
                this.scenario === "importance"
                  ? { id: "studio", label: "Design studio" }
                  : { id: "garden", label: "庭園" },
              kind: "notice",
              receivedAt: this.scenario === "importance" ? 1 : 50,
              description:
                "A new synthetic item arrived while you were reading.",
              source: "fake live feed",
            },
          ];

          for (const observer of this.listeners) {
            observer(this.items);
          }
        },
        this.scenario === "importance" ? 10000 : 3000,
      );
    }

    return () => {
      this.listeners.delete(listener);
    };
  }

  dispose(): void {
    this.disposed = true;
    clearTimeout(this.timer);
    this.listeners.clear();
  }
}
