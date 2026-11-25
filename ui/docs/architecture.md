# Ownership and enforcement

The optional terminal host owns presentation, composition, startup, package metadata,
and app tests under `apps/honeyforge-tui/`. Cohesive capabilities live under
`components/`. These paths are relative to the independently owned `ui/` project,
which owns workspace orchestration, compiler options, the locked install, and
TypeScript enforcement in `architecture/`, not product policy. Repository-wide
product context, licensing inventories, and attribution remain at the repository
root. There is no repository-wide runtime dependency set or shared business package.

## Attention inbox

`@honeyforge/attention-inbox-component` owns item observations, group importance, ordering, and
separate seen/actioned bookkeeping. Its ordinary surface exposes `AttentionInboxComponent`,
item observations, and the
observation capability: subscribing synchronously supplies the initial immutable
snapshot, then replacement snapshots; the returned function unsubscribes.
Dispose the component after its consumers stop. An internal core ordering-policy
function orders high before medium before low, then numeric receipt ascending,
then ordinal item identity. Labels, kind, markers, and delivery order are not axes.

Observed entries extend source items with immutable `importance`, `seen`, and `actioned` state.
The public `items.visit(id)` records a deliberate visit; `items.toggleActioned(id)`
reverses actioned without changing seen. Unknown identities are ignored. Both
operations publish replacement observations when state changes. Core retains the
markers by identity across source observations until component disposal; no source
write or publisher operation exists. Observation and marker operations reject use
after disposal. `items.setGroupImportance(groupId, importance)` sets a whole group's
session-local importance by stable identity, independently of labels and markers.
All groups default to medium; later items inherit their group's setting. Unknown
groups and unchanged settings are ignored. It publishes immutable replacements and
rejects use after disposal, like the marker operations. No settings are persisted.

The operation-colocated source abstraction in local `core/` supplies observations;
local `infrastructure/` implements the synthetic preview sources, including varied
receipt/tie data and delayed observations, never ranking policy.
`apps/honeyforge-tui/src/composition.ts` explicitly selects the restricted fake factory and parses
preview controls. Those controls are construction inputs, not item operations or
a provider schema. Each construction is fresh and disposal cancels pending arrivals.
To replace the fake, implement the core-owned source and select it through a
component-owned factory; do not expose provider types through the ordinary surface.

This UI component owns its public contract, core policy and ports, synthetic
driven adapter, and tests. It does not provide an HTTP/MCP service. Independent
attention-inbox and dispatch projects are not implemented here; no empty source
trees reserve those capabilities inside the UI project.

`apps/honeyforge-tui/src/terminal/` drives that ordinary surface. It owns selection identity, reading
position, Unicode display-width framing, responsive layout, and native renderer
lifecycle, not business ordering, importance/marker policy, or synthetic fixtures. Hide/show
is a presentation filter over complete observations, not a source mutation.
Only deliberate navigation/reading calls `visit`; render, resize, arrival, and
filter-driven replacement and importance changes do not. Component-owned tests exercise the public
observations and importance/marker operations; host-owned composition tests exercise
scenario selection and fresh-instance reset.
App-owned publishing resources retain the compiled app and capability workspaces
in an independent runtime artifact; see [runtime.md](runtime.md).

## Planning overview

`@honeyforge/planning-overview` owns scoped identity, containment validity,
immutable native-status observations, and whole-read outcomes. Its ordinary
`PlanningOverviewComponent.read()` surface retains one initial result for the
component lifetime: either complete roots with an observation time or a diagnostic
with no records. Nodes have ordinary children, not a closed record-kind enum.

An operation-local core read port receives neutral records. Core validates missing
parents, duplicate locations/identities, and cyclic containment, sorts siblings by
source-relative locator, and freezes the tree. Component-owned tests supply neutral
records at that existing internal port. There is no built-in source, document
discovery/parser, production factory, or published connector interface. The restricted
factory entrypoint exports nothing; infrastructure has no adapter.

Former `--view planning` and `--planning-source` startup is explicitly unavailable.
Composition rejects it before loading terminal code or accessing a source. The
generic planning renderer remains in the TUI app and consumes only neutral observations;
it has no executable startup route. It owns scoped selection, expansion, fitting,
safe display, full details, input, and renderer lifecycle. Inbox and planning do not
exchange records or share a business kernel.

## Component shape

Each capability becomes a private ESM npm workspace and a composite TypeScript
project. The attention inbox uses `@honeyforge/attention-inbox-component`; other
capabilities use `@honeyforge/<capability>`. Place files directly in the package root:

```text
components/<capability>/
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
and are accessible only from an app's `src/composition.ts`. Core owns policy and outward
ports; infrastructure implements them, never the reverse.

The UI-root TypeScript project has no source and references the app and components.
Each app compiles only its own `src/`, with app-owned output under `dist/`.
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
  component identities/exports, declared package edges, project-reference agreement,
  disjoint app/component compilation, source-free root orchestration, and package
  cycles. Components cannot depend on apps. It does not duplicate source-level lint analysis.
- **Architecture fixtures** exercise those two interfaces with disposable packages;
  they are not production business components or a second rule authority.

`build` fails architecture violations; `verify` additionally exercises the valid
and invalid fixtures. No separate bundler or loader bypasses Node's ESM exports.
Dynamic filesystem loading, custom loaders, and generated modules are not supported
extension mechanisms. Static analysis is not filesystem security or a replacement
for review of meaningful capability ownership and exported contracts.
