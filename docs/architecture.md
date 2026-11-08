# Ownership and enforcement

Terminal presentation, explicit composition, and startup live under `src/`.
`src/components/*` owns cohesive capabilities; `architecture/` owns enforcement,
not product policy. Do not add empty capabilities merely to populate a layout.

## Attention inbox

`@honeyforge/attention-inbox` owns item observations and receipt ordering. Its
ordinary surface exposes `AttentionInboxComponent`, item observations, and the
observation capability: subscribing synchronously supplies the initial immutable
snapshot, then replacement snapshots; the returned function unsubscribes.
Dispose the component after its consumers stop. Ordering is numeric receipt
ascending, then ordinal item identity, independent of labels and delivery order.

The operation-colocated source abstraction in local `core/` supplies observations;
local `infrastructure/` implements the synthetic initial, empty, and live sources.
`src/composition.ts` explicitly selects the restricted fake factory and parses
preview controls. Those controls are construction inputs, not item operations or
a provider schema. Each construction is fresh and disposal cancels pending arrivals.
To replace the fake, implement the core-owned source and select it through a
component-owned factory; do not expose provider types through the ordinary surface.

`src/terminal/` drives that ordinary surface. It owns selection identity, reading
position, Unicode display-width framing, responsive layout, and native renderer
lifecycle, not business ordering or synthetic fixtures. Component-owned tests
exercise observations; host-owned composition tests exercise selection of scenarios.
The runtime publisher retains each workspace manifest and compiled output, preserving
npm links without shipping component tests, source, or compilation metadata.

## Component shape

Each capability becomes a private ESM npm workspace `@honeyforge/<capability>` and
a composite TypeScript project. Place its files directly in its package root:

```text
src/components/<capability>/
  package.json
  tsconfig.json
  tsconfig.tests.json
  <capability>-component.ts
  <capability>-component-factories.ts
  core/
  infrastructure/
  tests/
```

There is no package-local `src/`, global shared/core/utils package, or wildcard
export. The supported exports are exactly `.` and `./component-factories`, with
explicit `types`/`import` targets under the component's own `dist/`. The ordinary
surface declares its capability-qualified component contract and selectively
exports supported contracts. Infrastructure and concrete classes stay private.
Factories select concrete adapters, explicitly return public component contracts,
and are accessible only from `src/composition.ts`. Core owns policy and outward
ports; infrastructure implements them, never the reverse.

Host compilation excludes component source and references component projects;
components compile their own root, core, and infrastructure files. Component tests
use their own test configuration/output and reference production declarations.
Add dependencies to the consumer manifest and corresponding project references;
workspace links alone are not declarations. Import siblings by public package name,
not filesystem paths or TypeScript path mappings.

## Authorities

- **npm exports** define reachable public package entry points.
- **TypeScript references** define disjoint compilation/declaration ownership.
- **Typed ESLint** (`architecture/eslint-plugin.mjs`) resolves imports with the
  active TypeScript program, follows exported symbol/type origins, and rejects
  deep/filesystem/alias bypasses, core-to-infrastructure direction, unauthorized
  factories, and concrete exposure through ordinary or nested/inferred surfaces.
  Type-only edges count. Static imports/exports, literal dynamic imports,
  `require`, import-equals, and import-type references are inspected. Unresolved
  and computed module loads fail closed rather than silently escaping inspection.
- **Manifest/project graph check** (`architecture/graph-check.mjs`) owns workspace
  identities/exports, declared package edges, project-reference agreement, and
  package cycles. It does not duplicate source-level lint analysis.
- **Architecture fixtures** exercise those two interfaces with disposable packages;
  they are not production business components or a second rule authority.

`build` fails architecture violations; `verify` additionally exercises the valid
and invalid fixtures. No separate bundler or loader bypasses Node's ESM exports.
Dynamic filesystem loading, custom loaders, and generated modules are not supported
extension mechanisms. Static analysis is not filesystem security or a replacement
for review of meaningful capability ownership and exported contracts.
