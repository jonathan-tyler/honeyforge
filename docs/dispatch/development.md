# Dispatch development

Dispatch uses the root Python application's development container, lockfile,
and build. Follow the [root environment setup](../attention-inbox/development.md#run-the-ordinary-checks)
and run these focused checks from the repository root inside the container:

```sh
uv sync --locked
.venv/bin/python architecture/check_imports.py
.venv/bin/python -m pytest -q architecture/tests
.venv/bin/python -m pytest -q tests/dispatch
```

The MCP tests use FastMCP with substituted Forgejo endpoints and disposable
SQLite. The Actions tests run the installed command against a loopback Forgejo
substitute, disposable Git repositories, and a deterministic task. Retention
checks advance a controlled clock and observe the actual spool, refs, package
requests, and claim behavior. The synthetic isolation case uses Linux Landlock
ABI 6 or later to check real access through an isolated Host/VM test launcher.
The local Dev Container tests use executable Dev Container CLI and Podman
substitutes to exercise configured selection, attempted mounts, entry, and stop
observations. They do not exercise Podman's actual mounts, entry or shutdown.
Neither suite establishes live Forgejo or Runner compatibility or validates a
production launcher.

## Verify the regular install

Build from the repository root with `uv build --wheel --out-dir output/dispatch`.
The root wheel contains Assignments, Executions, and the Dispatch commands. The
[root packaging check](../../tests/packaging/verify_installed.py) inspects the
wheel for both components, command metadata, and the MIT license. It also checks
installed Attention Inbox startup independently.

For Dispatch behavior, install the root wheel and locked dependencies, including
pytest and pytest-asyncio, in a disposable Python 3.13 environment outside the
checkout. From the environment's parent directory, run its Python with
`HONEYFORGE_REQUIRE_WHEEL=1` and `-I -m pytest -q /path/to/honeyforge/tests/dispatch`.
Do not install the application in editable mode or add its source to `PYTHONPATH`.

## Build the Linux Actions bundle

This is a separate PyInstaller one-directory archive for `honeyforge-dispatch-actions`
only. It does not replace the wheel for MCP or retention. Build as nonroot in the
pinned development container, from a clean checkout. Download the pinned build
RPMs into a disposable repository output directory using the container's configured
Hummingbird repository; do not install them:

```sh
mkdir -p output/dispatch/build-inputs
dnf download --from-repo=public-hummingbird-x86_64-rpms --destdir=output/dispatch/build-inputs \
  binutils-2.46.1-1.4.hum1.x86_64 \
  elfutils-debuginfod-client-0.197-3.hum1.x86_64 \
  elfutils-libelf-0.197-3.hum1.x86_64 \
  elfutils-libs-0.197-3.hum1.x86_64 \
  jansson-2.14-5.1.hum1.x86_64 \
  zlib-ng-2.3.3-6.1.hum1.x86_64
python3.13 -I deployment/dispatch/build_bundle.py output/dispatch/build-inputs
```

The build verifies the interpreter and RPM inputs. It installs hash-pinned wheels
from PyPI into a disposable build environment. Pass `--offline` to use an existing
hash-verified uv cache. When updating the runtime pins in
[`bundle-requirements.txt`](../../deployment/dispatch/bundle-requirements.txt),
keep them aligned with `uv.lock`; PyInstaller and its build-only dependencies are
pinned separately in that file. A successful build prints the archive SHA-256 and
writes it under `output/dispatch/<full-commit>/`. Repeated builds are not guaranteed
to produce identical bytes.

Unpack the archive into disposable storage outside the checkout. Keep
`_internal/` beside the executable and retain the enclosed license notices. Set
`HONEYFORGE_TEST_ACTIONS_EXECUTABLE` to the absolute path of the unpacked command
when running `tests/dispatch/test_assignment_execution.py` in the regular wheel
test environment. The fixture starts the supervisor from disposable storage with
an empty command search path, while the separate test driver and launcher use
their own tools. The test is not a native host compatibility check.

See [Dispatch operations](application.md) for operator settings and
[Dispatch internals](components/dispatch.md) for component ownership.
