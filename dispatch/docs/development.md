# Dispatch development environment

The dispatch Python environment is independent of the UI project. It provides
development tools only; there is no dispatch application yet.

## Enter the environment

Use Linux amd64, rootless Podman, Podman Compose and the Dev Container CLI on the
host. Run from the repository root, not `dispatch/`, so the complete checkout is
mounted and the initial working directory is the repository root:

```sh
devcontainer up --docker-path podman --docker-compose-path podman-compose \
  --workspace-folder "$PWD" --config dispatch/.devcontainer/devcontainer.json
devcontainer exec --docker-path podman --docker-compose-path podman-compose \
  --workspace-folder "$PWD" --config dispatch/.devcontainer/devcontainer.json bash
```

The workspace is `/workspaces/<repository-directory-name>`. Change to `dispatch/`
for project commands. Python, Git, a native extension compiler and Python headers,
uv, Ruff, pytest and basedpyright are installed by the environment definition.
Create project virtual environments with `uv venv --python python3.13`; use their
interpreter directly rather than activating them. No project dependencies are
declared until application development requires them.

For Neovim's built-in LSP client or another compatible client, configure
`basedpyright-langserver --stdio` with the Python project's root directory.
The server executable is on PATH; no editor or agent harness is installed.

## Rebuild and shutdown

After changing build inputs, build without cache and launch a new container:

```sh
devcontainer build --docker-path podman --docker-compose-path podman-compose \
  --workspace-folder "$PWD" --config dispatch/.devcontainer/devcontainer.json --no-cache
devcontainer up --docker-path podman --docker-compose-path podman-compose \
  --workspace-folder "$PWD" --config dispatch/.devcontainer/devcontainer.json \
  --remove-existing-container
```

Record the `containerId` returned by `up`. Stop that exact container from the host
with `podman stop <containerId>` when finished; preserve it for later reuse.

## Ordinary development boundary

The container runs as `nonroot` with UID alignment and no-new-privileges. It mounts
the checkout, not a container-runtime socket, and installs no container engine.
The mounted repository remains writable. This reduces accidental engine access;
it is not hostile-code isolation, a credential boundary or network-egress control.
Do not add engine sockets or host credential mounts to ordinary development.

The build context is only `.devcontainer/`, with an allowlist for the build file;
UI source and local workspace state are not image inputs. Package repositories
and Python package resolution still require network access during builds.
