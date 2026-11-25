# Development

Use a Linux amd64 host with rootless Podman and the Dev Container CLI available.
No host Node installation is needed for application tasks. The CLI's own runtime
is a host prerequisite, not the application runtime. Do not nest a container engine
inside development or mount its socket.

From the repository root:

```sh
devcontainer up --docker-path podman --docker-compose-path podman-compose \
  --workspace-folder "$PWD" --config ui/.devcontainer/honeyforge-tui/devcontainer.json
devcontainer exec --docker-path podman --docker-compose-path podman-compose \
  --workspace-folder "$PWD" --config ui/.devcontainer/honeyforge-tui/devcontainer.json \
  npm --prefix ui run verify
```

The development target restores pinned tools in `/opt/honeyforge-tools`, placing
`tsc`, `tsserver`, and `typescript-language-server` on PATH. The lifecycle hook
runs `npm --prefix ui ci` in the mounted repository. `nonroot` has a real writable home;
the CLI aligns its identity with the host user. Only this repository is mounted.
The selected definition uses `ui/apps/honeyforge-tui/Containerfile` with the
repository as its build context and `ui/.containerignore` as its explicit filter.
Only UI source and root legal resources are copied into build stages; independent
project source is not consumed. Lifecycle resources live beside the configuration.
Restore the mounted UI source with `npm --prefix ui ci` after lockfile changes.

## Quality tasks

Run these **inside development from `ui/`**, or use `npm --prefix ui` from the
repository root as above. The repository root has no npm workspace or dependency set.

- `npm ci`: clean, locked dependency restoration, including native optional packages.
- `npm run build`: composite ESM compilation and production architecture checks.
- `npm run typecheck`: forced TypeScript project build.
- `npm run lint`: typed ESLint, resolved ownership rules, and strict Pyright for
  the PTY harnesses. The optional development PTY check needs a Linux Python 3.14
  interpreter; the environment definition does not currently install Python.
- `npm run format:check` / `npm run format`: Prettier validation / formatting.
- `npm test`: component observations, preview composition, valid/invalid import,
  semantic public-surface, and package-graph fixtures.
- `npm run test:components`: component-owned tests through the public observation surface.
- `npm run check:architecture`: production lint plus manifest/project graph validation.
- `npm run test:lsp`: real stdio initialize, TS2322 mismatch, correction/clear, shutdown.
- `python3 apps/honeyforge-tui/tests/terminal_smoke.py`: optional direct development
  PTY exercise of the compiled app, using the available system interpreter without
  third-party Python packages. This does not verify an independent runtime image.
- `npm run verify`: build, typecheck, lint, formatting, tests, architecture, LSP,
  and license checks in fail-fast order; excludes the optional PTY exercise.
- `npm start`: compiled fake-backed attention inbox with Node's experimental FFI switch.
  Enter an interactive container terminal first; use q to quit. No MCP or database.

## Reading preview

After `npm run build`, run inside an interactive development terminal:

```sh
npm start
npm start -- --scenario empty
npm start -- --scenario live
npm start -- --scenario importance
```

The default is `initial`; `--scenario initial` is equivalent. Every launch visibly
identifies fake data and resets state. Initial has five items spanning all five kinds,
unequal descriptions, CJK and composed/combining Unicode, optional fields, and two
distinct group identities sharing a label. Empty has no items. Live starts with the
same five, then adds one notice three seconds after observation starts; it never
changes the surviving selected identity. Invalid arguments fail before terminal setup.

The `importance` scenario adds numeric-receipt and equal-time examples to the initial
items, then introduces an older studio notice after ten seconds. Use it to explore
group-wide ranking and selection stability as rows move, without a service prerequisite.

Use j/k or arrows to select, g/G for first/last, Enter to read, and Esc to return
to the list. While reading, j/k scroll, Ctrl-d/u or PageDown/PageUp page, and g/G
jump to the start/end. Details follow selection beside the list at 100 columns or
wider; below that width Enter opens full-screen details. q quits in either mode.
All identity, description, source, and opaque context text is available in details;
row ellipses do not discard it. Resize is supported. Below 24 columns or 7 rows,
an enlarge-terminal message replaces the view; q still quits.

Deliberate navigation (including first/last and paging) or Enter marks the visited
item seen. Initial display, resize, arrivals, filtering, and automatic replacement
selection do not. Press x to toggle actioned independently, in either list or
details. Press f to hide/show actioned rows; they remain visible by default, dimmed
but readable. A surviving selected identity stays selected; hiding the selected
row chooses the first visible row without marking it seen. If all rows are hidden,
f restores them. No item is deleted by filtering.

Row markers are `[u-]` (unseen), `[s-]` (seen), `[uA]` or `[sA]` (actioned).
Details spell out both markers. Markers and filter settings survive same-session
reading, arrivals, and layout changes, but reset on launch. They are bookkeeping
only: no approval, cancellation, completion, publisher signal, or permission to
resume work. There is no undo-seen control or disk persistence.

Press 1 for high, 2 for medium, or 3 for low importance for the selected item's entire
group, in either list or details. Rows and details show the current setting. All groups
start medium. Order is high, medium, low, then numeric oldest receipt and ordinal item
identity for ties, independent of kind, seen/actioned, and source labels. Equal display
labels do not combine groups. Existing and future items share their group's setting.
Changing importance preserves selected identity/details and does not mark an item seen.
Settings survive same-session navigation, reading, arrivals, filtering, and resize;
fresh launch resets to medium. Hidden items keep their settings and markers and return
in the correct order. This is reading order only, not publisher impact or permission
to execute work.

Rows use `?`, `◇`, `≡`, `!`, and `·` for question, approval, review, action, and
notice. Framing is padded by display cells, not JavaScript string length. No mouse
interaction, path opening, or business transition is provided. See [runtime.md](runtime.md)
for the independent-image verification boundary.

The LSP check uses a disposable configured TypeScript document, not a version-only
probe. Its client declares diagnostic support, and it removes its temporary files.

## Neutral planning capability

The planning component retains neutral observations, read outcomes, scoped identity,
and containment behavior without a built-in source. The generic renderer remains
available as app code, but is not selectable at startup. Former `--view planning`
or `--planning-source` arguments fail with a built-in-planning-unavailable diagnostic
before source access or terminal construction. There is no fake fallback, refresh,
source format, or connector-loading interface.

## Runtime verification and dependency maintenance

Read [runtime.md](runtime.md) for independent runtime packaging and host-native checks.
Generated artifacts belong in `ui/output/` or `ui/tests/output/`; neither is source.
Native distribution directories and licenses must survive production restoration.

After updating dependencies, regenerate root-owned `licensing/dependencies.json`
with `node licensing/inventory.mjs` from `ui/`, review all license/provenance changes, and run
`npm audit` and `npm audit --omit=dev`. Audit results are observations, not a
substitute for applicability triage. Do not blindly apply breaking audit fixes.
Refresh Hummingbird's catalog, platform manifests, SBOM, and vulnerability data
when updating base digests; preserve source-tag/platform comments in
`apps/honeyforge-tui/Containerfile`.
