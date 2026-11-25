import type { ConcreteSample } from "./infrastructure/concrete.js";
export interface SampleComponent {
  observe(listener: (items: readonly ConcreteSample[]) => void): () => void;
}
