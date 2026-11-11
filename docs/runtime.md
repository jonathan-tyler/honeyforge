# Runtime

This image runs the native-backed honeyforge fake attention-inbox triage preview
or a read-only local planning overview. It needs no MCP server or database and
resets presentation state on each launch. Node's experimental
FFI API and OpenTUI's matching native package are required; compiled JavaScript
alone is not a self-contained executable.

## Build and launch

Run on the host, from the repository root:

```sh
podman build --no-cache --target runtime -t localhost/honeyforge:runtime .
podman run --rm -it --env TERM=xterm-256color localhost/honeyforge:runtime
podman run --rm -it --env TERM=xterm-256color localhost/honeyforge:runtime --scenario empty
podman run --rm -it --env TERM=xterm-256color localhost/honeyforge:runtime --scenario live
podman run --rm -it --env TERM=xterm-256color localhost/honeyforge:runtime --scenario importance
```

The default/`initial` scenario has five synthetic items; `empty` has none; `live`
adds a notice after three seconds. Relaunch resets to the initial scenario state.
The `importance` scenario supplies varied receipts/ties and a ten-second older arrival;
1/2/3 set the selected group's high/medium/low reading importance, reset to medium
on every launch.
See [development.md](development.md#reading-preview) for the complete keymap and
content scenarios. Resize the terminal; q quits. Ctrl+C, SIGINT, SIGTERM, and SIGHUP use renderer
cleanup rather than immediate application `process.exit`. The renderer owns raw
input, alternate-screen lifecycle, repainting, and native teardown; application
code awaits its `closed` promise. SIGKILL cannot perform cleanup.

For planning, mount only the selected data directory read-only, not a home,
application checkout, or broader working tree:

```sh
podman run --rm -it --env TERM=xterm-256color \
  --mount "type=bind,source=/absolute/path/to/planning-data,target=/planning-data,ro=true" \
  localhost/honeyforge:runtime --view planning --planning-source /planning-data
```

The nonroot runtime needs read/search permission on the selected data. No source
data is baked into the image. See [planning reading](development.md#planning-reading)
for canonical locations, metadata rules, the outline keymap, full details, and
initial-read limitations. Planning uses the same native renderer cleanup signals.

The runtime has its own digest-pinned Hummingbird Node default base and directly
executes Node as UID/GID 65532 with `--experimental-ffi`. Its writable home is
`/app/home`. It does not depend on development lifecycle hooks or source mounts.
`build` and `development` independently inherit `build-base`. The build verifies
the project and publishes only compiled ESM, production packages and native assets,
notices, licensing inventory, and corresponding source archives. Application-added
compilers, LSP, lint/test tooling, and build caches are not in that artifact set.
Inherited base utilities (including npm and bash) are not claimed absent.

The default base's small-ICU Node also needs matching full ICU data for grapheme
segmentation. The runtime deliberately copies `nodejs26-full-i18n` data and its
license directory from the pinned builder and sets `NODE_ICU_DATA`. This is runtime
data, not a development tool. Its provenance/hash is in
[`licensing/runtime-additions.json`](../licensing/runtime-additions.json); retain it
when changing image construction. The terminal test exercises the segmentation path.

## Automated terminal check

Keep development running to supply the pinned terminal emulator used only by the
checker, then run on the host with Python 3.14 or later (standard library only):

```sh
python3 container/tests/runtime_smoke.py \
  --image localhost/honeyforge:runtime \
  --dev-container '<exact development container ID from devcontainer up>' \
  --workspace '/workspaces/<repository directory name>'
```

The host orchestrates disposable runtime containers through their real image
entrypoint. Inbox checks use no mounts. They verify initial/empty/live/reset behavior,
deliberate seen visits versus automatic selection, reversible actioned markers and
dimmed readable rows, hide/show with selected/all-hidden safety, aligned
caps by actual terminal cell columns, selection-following details, complete long
description/source/context through keyboard paging (wrapped whitespace normalized), optional fields,
Unicode, and selection stability on arrival. It resizes from 140x30 to 64x18 and
back, verifies a fresh repaint, and exercises q/Ctrl+C/SIGINT/SIGTERM exit,
alternate-screen/cursor/input-mode reset, host PTY termios restoration, and the
exported runtime artifact boundary (including workspace outputs and the fake).
Captured bytes are decoded by xterm with its Unicode 11 width provider in
development. Its default Unicode 6 tables mismeasure modern emoji and corrupt
differential frame replay. The application never runs there as a substitute for
this check. The checker removes its runtime subjects
even on failure and writes `tests/output/runtime-terminal.json` on success.
The importance scenario exercises real 1/2/3 input, exact tier/receipt/tie order,
existing and late group items, unvisited selected details after automatic movement,
and importance retention with filtering, both layouts, and resize. A later fresh
process independently checks medium defaults and reset markers.
Planning checks use exactly one read-only synthetic planning-data mount, with no
development/application source mount. They verify both containment families,
native/missing status, initial expansion, keyboard expansion/collapse/parent/child
navigation, repeated scoped IDs, complete long/Unicode details, narrow/wide/tiny
resize, empty/error/safe-text states, and q/Ctrl+C/SIGINT/SIGTERM restoration.
Source byte hashes and the mount's read-only flag are checked independently.
Stop the development subject from the host when finished; retain its state if needed.

For fail-fast exact-source verification, `bash container/verify.sh BASE RESULT
DEV_CONTAINER CONTAINER_WORKSPACE` requires a clean checkout at the full RESULT
commit. Besides the OCI engine and host Python, it uses Bash, curl, jq, ShellCheck,
and util-linux `script`/`timeout`. It runs clean restore/quality tasks, interactive
`npm start`, an uncached runtime build and PTY checks, manifest/catalog refresh, and
vulnerability observations; it checks the revision and worktree again at the end.
It reuses the explicitly supplied development subject and does not own its shutdown.

## Limits and redistribution

Only linux/amd64 glibc and text rendering are supported here. There is no graphics,
GPU, Bun application runtime, external service, or multi-platform claim. Dimensions
below 24 columns or 7 rows for inbox (8 rows for planning) show an enlarge-terminal
message; the normal view needs at least that size. The inbox side-by-side layout
begins at 100 columns; planning details use the full screen at every supported width.
Experimental FFI and upstream native changes require
reverification on updates. Image builds require registry and corresponding-source
network access; downloads fail closed on hash mismatch.

The native package also includes statically linked FFmpeg. Runtime source archives
exist for LGPL compliance, not as application development tooling. See
[third-party notices](../THIRD_PARTY_NOTICES.md) and
[relinking](../licensing/relinking.md) before redistributing or slimming the image.
Retain base-image notices. Current upstream vulnerability reports must be triaged;
successful tests are not a security clearance.

Inbox triage is synthetic session-local bookkeeping only: no real publication,
persistence, business-workflow transition, publisher/execution priority, search, session
launching, or path execution. The planning view remains read-only.
Terminal font and ambiguous-width conventions may differ; the cell-alignment check
covers the supplied Unicode text, not every terminal/font combination.
