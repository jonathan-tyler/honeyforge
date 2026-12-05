# Develop against a private SilverBullet space

Use the Knowledge Base Dev Container for repository commands and the standalone
companion for synthetic data. The companion does not require the Dev Container or
the shared Compose deployment. It runs the official SilverBullet `3.0.1-slim`
image pinned to its Linux/AMD64 manifest. The slim image has no Chromium and the
fixture also turns off the Runtime API in `server.json`, so native MCP cannot
evaluate Lua. Browser-side SilverBullet behavior is unchanged.

## Prepare rootless Podman

From the Git root on Linux/AMD64, use local rootless Podman 5.8.9, Python 3.13+ and
`ss`. To build and enter the Dev Container, also install the Dev Container CLI
and Podman Compose. Use a dedicated checkout without private data: it is the
only host bind in the development container.

The Podman shim replaces the engine's automatic subscription mounts, OCI hooks,
CDI directories and registry auth with private empty inputs. Keep these inputs
through shutdown. Do not replace the shim with a bare `podman` command for
workload startup on hosts that may inject credentials.

```sh
export KB_PODMAN_HOME="$(mktemp -d)"
export KB_PODMAN_STORAGE_CONF="$(podman info --format '{{.Store.ConfigFile}}')"
mkdir -p "$KB_PODMAN_HOME/.config/containers" "$KB_PODMAN_HOME/hooks"
: > "$KB_PODMAN_HOME/.config/containers/mounts.conf"
printf '{"auths":{}}\n' > "$KB_PODMAN_HOME/auth.json"
export DOCKER_CONFIG="$KB_PODMAN_HOME"
export KB_ENGINE="$PWD/deployment/knowledge-base/isolated-podman"
"$KB_ENGINE" info --format '{{.Host.Security.Rootless}} {{.Host.Arch}}'
```

Expect `true amd64`. On Podman 5.8.9, Libpod uses the explicit default
mounts-file flag and Buildah uses the first existing rootless config,
`$HOME/.config/containers/mounts.conf`, before system or vendor entries. The shim
requires that file and the hook directory to be empty, isolates its `HOME`,
and refuses unknown engine versions or FIPS mode. Review those engine paths and
their mount precedence before updating the guard for another version.

## Build and enter the Dev Container

Use a unique development subject label for each checkout and run. Save the
container ID from `up` to stop that subject when done.

```sh
config="$PWD/.devcontainer/knowledge-base/devcontainer.json"
subject="knowledge-base-$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')"
devcontainer up --workspace-folder "$PWD" --config "$config" \
  --docker-path "$KB_ENGINE" --docker-compose-path /usr/sbin/podman-compose \
  --id-label "devcontainer.local_folder=$PWD" --id-label "local.knowledge-base.dev=$subject"
devcontainer exec --workspace-folder "$PWD" --config "$config" \
  --docker-path "$KB_ENGINE" --docker-compose-path /usr/sbin/podman-compose \
  --id-label "devcontainer.local_folder=$PWD" --id-label "local.knowledge-base.dev=$subject" \
  bash
```

`pwd` should be the checkout under `/workspaces`; `id` should show a non-root
user. The configuration does not mount an engine socket or publish any ports.
Exit the shell, then run `"$KB_ENGINE" stop <container-id>` when done.

## Run or verify the companion

Run these **host** commands from the Git root, using the private Podman setup
above. Each run allocates a new project name, network, volume and free loopback
port. Run it only on a trusted development host: local processes can reach the
first-run wizard until it creates the throwaway account. Never point the fixture
at a real space or reuse its disposable grants.

```sh
# Serve until Ctrl+C; prints a local browser URL and a throwaway login.
python3 -B deployment/knowledge-base/companion.py

# Verify, restart, read back and tear down automatically.
python3 -B deployment/knowledge-base/companion.py --smoke
```

The smoke signs in through browser HTTP and registers a synthetic connected app.
It approves only Fixture Notes through SilverBullet's native OAuth consent
page, using PKCE, not a file API token. It checks anonymous denial, the decoy
space outside the grant, Lua denial, both notes and their shared image. It
writes a test edit through MCP, repeats exclusive-create seeding, restarts the
same companion and checks the original bytes and edit through MCP and the
volume. The test prints no password, cookie, authorization code or bearer token.

Both modes remove only the created companion container, network and volume.
After an uncatchable interruption, use the printed IDs to check ownership
before removing those exact resources. Do not prune shared engine state.
The [Docker guide](https://docs.silverbullet.md/Administration/Server/Docker)
and [MCP guide](https://docs.silverbullet.md/Integrations/MCP) describe the
upstream interfaces.
