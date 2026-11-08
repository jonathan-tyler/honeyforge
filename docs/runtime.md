# Runtime

This image runs a native-backed terminal smoke application, not a completed
attention inbox. It displays honeyforge and q-to-quit guidance. Node's experimental
FFI API and OpenTUI's matching native package are required; compiled JavaScript
alone is not a self-contained executable.

## Build and launch

Run on the host, from the repository root:

```sh
podman build --no-cache --target runtime -t localhost/honeyforge:runtime .
podman run --rm -it --env TERM=xterm-256color localhost/honeyforge:runtime
```

Resize the terminal; q quits. Ctrl+C, SIGINT, SIGTERM, and SIGHUP use renderer
cleanup rather than immediate application `process.exit`. The renderer owns raw
input, alternate-screen lifecycle, repainting, and native teardown; application
code awaits its `closed` promise. SIGKILL cannot perform cleanup.

The runtime has its own digest-pinned Hummingbird Node default base and directly
executes Node as UID/GID 65532 with `--experimental-ffi`. Its writable home is
`/app/home`. It does not depend on development lifecycle hooks or source mounts.
`build` and `development` independently inherit `build-base`. The build verifies
the project and publishes only compiled ESM, production packages and native assets,
notices, licensing inventory, and corresponding source archives. Application-added
compilers, LSP, lint/test tooling, and build caches are not in that artifact set.
Inherited base utilities (including npm and bash) are not claimed absent.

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
entrypoint, with no mounts. It verifies native rendering, a fresh repaint from
80x24 to 46x16, q/Ctrl+C/SIGINT/SIGTERM exit, alternate-screen/cursor/input-mode
reset, host PTY termios restoration, and the exported runtime artifact boundary.
Captured bytes are decoded by xterm in development; the application never runs
there as a substitute for this check. The checker removes its runtime subjects
even on failure and writes `tests/output/runtime-terminal.json` on success.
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
must be large enough for the two short lines; arbitrarily tiny terminals cannot
display them simultaneously. Experimental FFI and upstream native changes require
reverification on updates. Image builds require registry and corresponding-source
network access; downloads fail closed on hash mismatch.

The native package also includes statically linked FFmpeg. Runtime source archives
exist for LGPL compliance, not as application development tooling. See
[third-party notices](../THIRD_PARTY_NOTICES.md) and
[relinking](../licensing/relinking.md) before redistributing or slimming the image.
Retain base-image notices. Current upstream vulnerability reports must be triaged;
successful tests are not a security clearance.
