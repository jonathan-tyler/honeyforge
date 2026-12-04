# Agentgateway development

Use this Dev Container for gateway development tooling, not to start an
Agentgateway service. Run the following from the Git root on Linux amd64 with
rootless Podman, Podman Compose, and the Dev Container CLI:

```sh
devcontainer up --docker-path podman --docker-compose-path podman-compose \
  --workspace-folder "$PWD" --config .devcontainer/agentgateway/devcontainer.json
devcontainer exec --docker-path podman --docker-compose-path podman-compose \
  --workspace-folder "$PWD" --config .devcontainer/agentgateway/devcontainer.json bash
```

The shell opens as `nonroot` at `/workspaces/<checkout-name>`, with the full
checkout mounted. Work under `gateway/`. The image supplies Python 3.13, uv,
Ruff, pytest, `basedpyright-langserver --stdio`, Git, curl, jq, and Zsh.
Use uv to manage project dependencies in a virtual environment rather than
installing them into the image's shared tool environment.

The configuration does not mount a container runtime socket or host credentials.
Do not add them when entering the workspace. When done, exit the shell and run
`podman stop <containerId>` on the host, using the ID reported by `up`.

If Podman creates the container but `up` hangs waiting for startup, check
`podman ps` and stop the container created by that invocation before retrying.
With Podman's journald event backend on WSL, retry `up` with
`--docker-arg=--events-backend=file` to select the file event backend for that
invocation without changing host configuration.
