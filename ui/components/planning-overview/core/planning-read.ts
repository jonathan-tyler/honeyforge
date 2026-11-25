export interface PlanningNode {
  readonly identity: string;
  readonly id: string;
  readonly name: string;
  readonly status: string;
  readonly locator: string;
  readonly children: readonly PlanningNode[];
}

export type PlanningReadOutcome =
  | {
      readonly state: "ready";
      readonly source: string;
      readonly observedAt: string;
      readonly roots: readonly PlanningNode[];
    }
  | {
      readonly state: "error";
      readonly source: string;
      readonly diagnostic: string;
    };

export interface PlanningRecord {
  readonly id: string;
  readonly name: string;
  readonly status: string | null;
  readonly locator: string;
  readonly parentLocator?: string;
}

/** Operation-local read port; implementations never supply partial successful reads. */
export interface PlanningReadSource {
  read(): Promise<readonly PlanningRecord[]>;
}
