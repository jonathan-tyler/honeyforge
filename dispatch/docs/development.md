# Dispatch development

## Enter the environment

Use Linux amd64, rootless Podman, Podman Compose and the Dev Container CLI on the
host. Run from the repository root so the complete checkout is mounted and entry
starts at `/workspaces/<repository-directory-name>`:

```sh
export CONTAINERS_CONF_OVERRIDE="$PWD/dispatch/.devcontainer/containers.conf"
devcontainer up --docker-path podman --docker-compose-path podman-compose \
  --workspace-folder "$PWD" --config dispatch/.devcontainer/devcontainer.json
devcontainer exec --docker-path podman --docker-compose-path podman-compose \
  --workspace-folder "$PWD" --config dispatch/.devcontainer/devcontainer.json bash
```

Keep the export in the host shell used for build, entry and shutdown. It selects
file-backed Podman events so CLI startup does not depend on host journal event
delivery; it does not edit the host's Podman configuration files. It overrides
any existing `CONTAINERS_CONF_OVERRIDE` value in that shell.

The container uses `nonroot`, aligned to the host user's UID/GID, with a writable
checkout and home. It has no container engine or mounted runtime socket.

## Project commands

Inside the container, change to `dispatch/`. Run
`uv sync --locked --python python3.13` to install the project and its locked
check tools in `.venv`. Run these independently selectable checks:

```sh
uv lock --check
.venv/bin/ruff format --check src tests architecture
.venv/bin/ruff check src tests architecture
.venv/bin/basedpyright
.venv/bin/lint-imports --no-cache
mkdir -p ../output
.venv/bin/pytest -q --basetemp ../output/dispatch-tests
uv pip check --python .venv/bin/python
```

The container provides Python, Git, uv, and the `basedpyright-langserver --stdio`
language server.

See [submission and inspection](application.md) for operator configuration and
[Dispatch internals](components/dispatch.md) for component ownership.

The MCP tests exercise FastMCP against substituted Forgejo endpoints and local
SQLite. The Actions tests also run the installed entrypoint against a loopback
Forgejo substitute, real disposable Git repositories and a deterministic fixture
process. The architecture fixtures exercise Import Linter against valid and
invalid package copies. These checks do not establish live Forgejo or Runner
compatibility, worker sandboxing, or the production launcher's stop guarantees.

## Verify distribution artifacts

From `dispatch/`, build the wheel and source distribution:

```sh
uv build --out-dir ../output/dispatch-dist
```

Inspect both archives for the project-local `LICENSE.md` and verify that the
source distribution contains the maintained `docs/`. To check the regular wheel,
install it with its declared dependencies and the locked pytest and pytest-asyncio
versions into a fresh Python 3.13 environment under repository-root `output/`.
From outside the source tree, run that environment's pytest against
`dispatch/tests/` with `HONEYFORGE_REQUIRE_WHEEL=1`. Do not use an editable
install or add `src/` to `PYTHONPATH`. Run the architecture fixtures separately
in the development environment.

## Rebuild and shutdown

After changing build inputs, rebuild and replace the development container from
the repository root in the host shell configured above:

```sh
devcontainer build --docker-path podman --docker-compose-path podman-compose \
  --workspace-folder "$PWD" --config dispatch/.devcontainer/devcontainer.json --no-cache
devcontainer up --docker-path podman --docker-compose-path podman-compose \
  --workspace-folder "$PWD" --config dispatch/.devcontainer/devcontainer.json \
  --remove-existing-container
```

Record the `containerId` returned by `up`. When finished, stop that exact container
from the host with `podman stop <containerId>`; preserve it for later reuse.
