# Dispatch development environment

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

Inside the container, change to `dispatch/`. Install the locked project and its
development dependencies with `uv sync --locked --python python3.13`. Use the
project environment directly. Run checks on the relevant source or test paths:

```sh
.venv/bin/ruff check <paths>
.venv/bin/ruff format --check <paths>
.venv/bin/basedpyright
.venv/bin/lint-imports --no-cache
.venv/bin/pytest <test-paths>
```

Python, Git, uv and these check tools are installed by the environment definition.
The Python language server is available as `basedpyright-langserver --stdio`.

See [submission and inspection](application.md) for application configuration,
the component boundary checks and regular-wheel verification.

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
