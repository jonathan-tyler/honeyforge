import type { ConcreteSample } from "./infrastructure/concrete.js";
export interface SampleComponent {
  readonly nested: { readonly concrete: ConcreteSample };
}
