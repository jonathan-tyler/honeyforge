import type { PlanningOverviewComponent } from "../planning-overview-component.js";
import type {
  PlanningNode,
  PlanningReadOutcome,
  PlanningReadSource,
} from "./planning-read.js";

export class PlanningOverviewComponentApplication implements PlanningOverviewComponent {
  private observation?: Promise<PlanningReadOutcome>;

  constructor(
    private readonly source: string,
    private readonly reader: PlanningReadSource,
  ) {}

  read(): Promise<PlanningReadOutcome> {
    this.observation ??= this.load();
    return this.observation;
  }

  private async load(): Promise<PlanningReadOutcome> {
    try {
      const records = await this.reader.read();
      const byLocator = new Map(
        records.map((record) => [record.locator, record]),
      );

      if (byLocator.size !== records.length) {
        throw new Error("Duplicate source location");
      }

      for (const record of records) {
        if (record.parentLocator && !byLocator.has(record.parentLocator)) {
          throw new Error(`Missing canonical parent: ${record.locator}`);
        }
      }

      const identities = new Set<string>();
      const visited = new Set<string>();
      const build = (
        parentLocator: string | undefined,
        ancestors: readonly string[],
      ): readonly PlanningNode[] => {
        return Object.freeze(
          records
            .filter((record) => record.parentLocator === parentLocator)
            .sort((a, b) =>
              a.locator < b.locator ? -1 : a.locator > b.locator ? 1 : 0,
            )
            .map((record): PlanningNode => {
              const path = [...ancestors, record.id];
              const identity = JSON.stringify([this.source, ...path]);

              if (identities.has(identity)) {
                throw new Error(`Duplicate scoped identity: ${record.locator}`);
              }

              identities.add(identity);
              visited.add(record.locator);

              return Object.freeze({
                identity,
                id: record.id,
                name: record.name,
                status: record.status?.trim() ? record.status : "Not recorded",
                locator: record.locator,
                children: build(record.locator, path),
              });
            }),
        );
      };

      const roots = build(undefined, []);

      if (visited.size !== records.length) {
        throw new Error("Invalid cyclic containment");
      }

      return Object.freeze({
        state: "ready",
        source: this.source,
        observedAt: new Date().toISOString(),
        roots,
      });
    } catch (error) {
      const message =
        error instanceof Error ? error.message : "Planning read failed";
      const diagnostic = Array.from(message, (character) => {
        const code = character.codePointAt(0)!;

        return code < 32 || (code >= 127 && code < 160)
          ? `\\u{${code.toString(16)}}`
          : character;
      }).join("");

      return Object.freeze({ state: "error", source: this.source, diagnostic });
    }
  }
}
