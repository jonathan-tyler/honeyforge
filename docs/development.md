# Development

Use a Linux amd64 host with rootless Podman and the Dev Container CLI available.
No host Node installation is needed for application tasks. The CLI's own runtime
is a host prerequisite, not the application runtime. Do not nest a container engine
inside development or mount its socket.

From the repository root:

```sh
devcontainer up --docker-path podman --docker-compose-path podman-compose \
  --workspace-folder "$PWD"
devcontainer exec --docker-path podman --docker-compose-path podman-compose \
  --workspace-folder "$PWD" npm run verify
```

The development target restores pinned tools in `/opt/honeyforge-tools`, placing
`tsc`, `tsserver`, and `typescript-language-server` on PATH. The lifecycle hook
runs `npm ci` in the mounted repository. `nonroot` has a real writable home;
the CLI aligns its identity with the host user. Only this repository is mounted.
After changing the lockfile or container definition, rebuild/recreate development
with the CLI rather than repairing an existing container manually.

## Quality tasks

Run these **inside development**, using CLI `exec` as above:

- `npm ci`: clean, locked dependency restoration, including native optional packages.
- `npm run build`: composite ESM compilation and production architecture checks.
- `npm run typecheck`: forced TypeScript project build.
- `npm run lint`: typed ESLint, resolved ownership rules, and strict Pyright for
  the host-only PTY harness. Python itself is not installed in development.
- `npm run format:check` / `npm run format`: Prettier validation / formatting.
- `npm test`: component observations, preview composition, valid/invalid import,
  semantic public-surface, and package-graph fixtures.
- `npm run test:components`: component-owned tests through the public observation surface.
- `npm run check:architecture`: production lint plus manifest/project graph validation.
- `npm run test:lsp`: real stdio initialize, TS2322 mismatch, correction/clear, shutdown.
- `npm run verify`: all of the above checks in fail-fast order.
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
interaction, path opening, or business-workflow transition is provided. See [runtime.md](runtime.md)
for independent-image launches and the automated terminal oracle.

The LSP check uses a disposable configured TypeScript document, not a version-only
probe. Its client declares diagnostic support, and it removes its temporary files.

## Planning reading

After building, run inside an interactive development terminal:

```sh
npm start -- --view planning --planning-source /path/to/selected-source
```

Select the source directory itself; no parent-root discovery takes place. Relative
paths resolve against launch cwd. Planning requires a source and rejects inbox
scenario controls; the default launch and `--view inbox` keep the synthetic inbox.
Invalid combinations fail before terminal setup.

The outline has ID, Name, and Status columns. Roots initially expand one level;
deeper branches start collapsed. Use j/k or arrows to select, l/Right to expand
or enter the first child, and h/Left to collapse or move to the parent. Enter opens
full details; j/k scroll, Ctrl-d/u or PageDown/PageUp page, and g/G jump to the
first/last row or detail line. Esc returns to the outline; q quits in every state.
At least 24 columns and 8 rows are needed for normal display. Resizing retains the
selected scoped identity. Full source, name, status, identity, and locator remain
keyboard-readable in details even when columns are abbreviated.

The source adapter reads only these active locations beneath the selected directory:

```text
deliverables/prdNN-<slug>/prdNN-<slug>.md
deliverables/prdNN-<slug>/tickets/tktNN-<slug>.md
deliverables/prdNN-<slug>/assignments/tktNN-<slug>/{asnNN,usrNN}-<slug>.md
wayfinding/mapNN-<slug>/mapNN-<slug>.md
wayfinding/mapNN-<slug>/decisions/decNN-<slug>.md
```

Containment follows those locations, not links or body text. Assignment folders
identify their parent by ticket ID even if the folder slug differs. Filename IDs
are scoped by source and ancestors; explicit metadata IDs must match, ignoring
case. Name precedence is nonempty YAML title, first H1 with a matching ID prefix
removed, then readable filename slug. YAML status strings display without a
universal enum; missing/empty strings display `Not recorded`. Non-string observed
metadata, unreadable recognized files, expected symlinks, missing canonical parents,
and duplicate identities fail the entire read visibly. Enter shows full diagnostics.
Empty collections are valid; an absent source is an error. Terminal controls are
escaped rather than executed. Document bodies, paths, and links never launch tools.

Archives, arbitrary Markdown, state/context documents, evidence, checkouts, and
transport/results are not traversed. Active records remain visible even with done
statuses. The header shows the initial successful observation time, not record
modification time. There is no refresh/retry-in-process, polling, source writing,
saved UI state, or status/liveness inference; relaunch to observe a new initial read.

## Runtime verification and dependency maintenance

Follow [runtime.md](runtime.md) to build and exercise the independent runtime image.
Generated artifacts belong in `output/` or `tests/output/`; neither is source.
Native distribution directories and licenses must survive production restoration.

After updating dependencies, regenerate `licensing/dependencies.json` with
`node licensing/inventory.mjs`, review all license/provenance changes, and run
`npm audit` and `npm audit --omit=dev`. Audit results are observations, not a
substitute for applicability triage. Do not blindly apply breaking audit fixes.
Refresh Hummingbird's catalog, platform manifests, SBOM, and vulnerability data
when updating base digests; preserve source-tag/platform comments in Containerfile.
