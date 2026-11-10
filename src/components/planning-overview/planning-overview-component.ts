import type { PlanningReadOutcome } from "./core/planning-read.js";

export interface PlanningOverviewComponent {
  /** A single best-effort initial read, retained for this component's lifetime. */
  read(): Promise<PlanningReadOutcome>;
}

export type {
  PlanningNode,
  PlanningReadOutcome,
} from "./core/planning-read.js";
