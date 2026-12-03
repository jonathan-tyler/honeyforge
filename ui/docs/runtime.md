# Runtime packaging

The source workspace currently builds the optional fake-backed attention inbox TUI
under `apps/honeyforge-tui/`. Built-in planning startup is unavailable. Source
development checks do not establish that the independent runtime image is ready.

## Build and verification

Use `ui/apps/honeyforge-tui/Containerfile` with the repository root as build context
and explicitly select `ui/.containerignore`.
The repository-presented development configuration is
`ui/.devcontainer/honeyforge-tui/devcontainer.json`; select it explicitly as described
in [development.md](development.md). TypeScript orchestration and architecture
enforcement belong to `ui/`, while publishing and native verification live under
`ui/apps/honeyforge-tui/container/`. Root legal resources are explicit build inputs,
not a shared business dependency.

Inside development from `ui/`, build first with `npm run build`, then
`npm run publish:runtime` restores production dependencies into `ui/output/runtime/`
(repository-relative), retaining compiled app/component workspace paths, native assets,
notices, and checksum-verified corresponding sources. It does not copy source,
tests, unrelated projects, or development tooling. The compiler-only TypeScript peer is
removed after restoration, along with OpenTUI's test payloads; the required
`web-tree-sitter` peer, runtime libraries, and grammar assets remain. The image starts
`/app/apps/honeyforge-tui/dist/main.js` directly with Node's FFI switch.

Run `npm run check:runtime` from `ui/` after publishing for socket-free installed
artifact checks: compiled packages, native/grammar assets, notices, source hashes,
development-content exclusions, and planning-startup rejection before terminal
construction. This does not launch a runtime image, exercise native rendering,
or establish that the authored development definition builds or launches.

On the host, build the independent runtime with an isolated local tag:

```sh
podman build --ignorefile ui/.containerignore \
  --file ui/apps/honeyforge-tui/Containerfile --target runtime \
  --tag localhost/honeyforge-preview:runtime .
podman run --rm -it localhost/honeyforge-preview:runtime --scenario initial
```

For exact-candidate verification, commit first, launch the selected development
definition, then use the host orchestration interface below. Supply full immutable
commit IDs, the exact development container ID and mounted UI project path, and a
runtime tag owned by this verification run. The checker requires clean host and
mounted worktrees and never changes Git exclusions. Host prerequisites include
Linux Python 3.14+, Podman, shellcheck, script, timeout, curl, and jq.

```sh
cd ui
bash apps/honeyforge-tui/container/verify.sh \
  "$BASE_REVISION" "$RESULT_REVISION" "$DEV_CONTAINER" "$CONTAINER_UI_WORKSPACE" \
  localhost/honeyforge-preview:runtime
```

The runner uses the development subject for clean locked installation, quality/LSP/
license checks and screen decoding. Actual PTY application processes run in freshly
created runtime containers without source mounts; the host checker exports their
filesystems to inspect native/grammar assets, exclusions, notices, and source hashes.
It also checks removed planning startup arguments against the actual image. Disposable
runtime subjects are removed on exit; the caller owns stopping its development subject.

## Native artifact obligations

Preserve `build-base`, `development`, `build`, and `runtime` stage identities and
the selected digest-pinned base images. Node's experimental FFI API, matching
OpenTUI linux/amd64 glibc native package, assets, and full ICU data are required;
compiled JavaScript alone is not a self-contained executable. Preserve nonroot
execution, writable workspace/home, locked restoration, and the independent runtime
artifact boundary without a development/application source mount.

Fresh verification must build and launch the presented development
environment, exercise LSP and quality commands there, and exercise the actual runtime
entrypoint through a PTY. It must cover fake scenarios, session-local seen/actioned
and importance behavior, filtering, complete keyboard reading, Unicode cell alignment,
wide/narrow/tiny layouts, resize, arrivals, reset, q/Ctrl+C/signals, terminal-mode
restoration, and artifact exclusions. The development PTY check is not a substitute.

## Attribution and redistribution

Retain production package directories, original notices, native assets, and verified
corresponding-source archives. The native package includes statically linked FFmpeg;
its source archives are for LGPL compliance, not development tooling. See
[third-party notices](../../THIRD_PARTY_NOTICES.md) and
[relinking](../../licensing/relinking.md) before redistributing or slimming an image.
Retain base-image notices and the provenance of copied files in
`licensing/runtime-additions.json`. `npm run check:licenses` checks source-stage
inventories and the builder's ICU data and npm license, not the contents or
licensing completeness of an unbuilt final artifact.

There is no multi-platform, remote provider, persistence, real publishing, or dispatch
claim. Experimental FFI/native changes require reverification. Successful functional
checks are not a security clearance; triage current vulnerability observations before
redistribution. Terminal/font ambiguous-width conventions can differ from the supplied
Unicode test data.
