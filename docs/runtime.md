# Runtime packaging

The source workspace currently builds the optional fake-backed attention inbox TUI
under `apps/honeyforge-tui/`. Built-in planning startup is unavailable. Source
development checks do not establish that the independent runtime image is ready.

## Pending environment and packaging adaptation

The root `Containerfile`, `.devcontainer/devcontainer.json`, lifecycle setup, and
`container/` publishing/native-runtime resources remain in their existing locations.
They have not been adapted to the new app/component layout. In particular:

- `container/publish.mjs` still copies root `dist/` and discovers workspaces under
  `src/components/`, rather than the app and top-level components.
- The runtime entrypoint still names `/app/dist/main.js`; the app now emits
  `apps/honeyforge-tui/dist/main.js`.
- `container/verify.sh` and `container/tests/runtime_smoke.py` still assume the
  former output/package layout. Reader-specific runtime fixtures have been removed.
- The development definition still restores root tooling in `/opt/honeyforge-tools`;
  a fresh build/launch with the changed workspace manifests remains unverified.

The intended environment layout places the Containerfile under `apps/honeyforge-tui/`
and its presented configuration under `.devcontainer/honeyforge-tui/`, with app-owned
publishing and runtime checks. Until that adaptation is complete, do not use the
retained runtime build/check commands as release-readiness evidence.

## Native artifact obligations

Preserve `build-base`, `development`, `build`, and `runtime` stage identities and
the selected digest-pinned base images. Node's experimental FFI API, matching
OpenTUI linux/amd64 glibc native package, assets, and full ICU data are required;
compiled JavaScript alone is not a self-contained executable. Preserve nonroot
execution, writable workspace/home, locked restoration, and the independent runtime
artifact boundary without a development/application source mount.

Fresh verification after adaptation must build and launch the presented development
environment, exercise LSP and quality commands there, and exercise the actual runtime
entrypoint through a PTY. It must cover fake scenarios, session-local seen/actioned
and importance behavior, filtering, complete keyboard reading, Unicode cell alignment,
wide/narrow/tiny layouts, resize, arrivals, reset, q/Ctrl+C/signals, terminal-mode
restoration, and artifact exclusions. The development PTY check is not a substitute.

## Attribution and redistribution

Retain production package directories, original notices, native assets, and verified
corresponding-source archives. The native package includes statically linked FFmpeg;
its source archives are for LGPL compliance, not development tooling. See
[third-party notices](../THIRD_PARTY_NOTICES.md) and
[relinking](../licensing/relinking.md) before redistributing or slimming an image.
Retain base-image notices and the ICU provenance in `licensing/runtime-additions.json`.
`npm run check:licenses` checks source-stage inventories and installed ICU data, not
the contents or licensing completeness of an unbuilt final artifact.

There is no multi-platform, remote provider, persistence, real publishing, or dispatch
claim. Experimental FFI/native changes require reverification. Successful functional
checks are not a security clearance; triage current vulnerability observations before
redistribution. Terminal/font ambiguous-width conventions can differ from the supplied
Unicode test data.
