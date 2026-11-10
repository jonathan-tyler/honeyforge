import type { PlanningOverviewComponent } from "./planning-overview-component.js";
import { PlanningOverviewComponentApplication } from "./core/planning-overview-component-application.js";
import { LocalWorkflowSource } from "./infrastructure/local-workflow-source.js";

export interface CreateLocalWorkflowPlanningOverviewComponentOptions {
  readonly source: string;
}

export function createLocalWorkflowPlanningOverviewComponent(
  options: CreateLocalWorkflowPlanningOverviewComponentOptions,
): PlanningOverviewComponent {
  return new PlanningOverviewComponentApplication(
    options.source,
    new LocalWorkflowSource(options.source),
  );
}
