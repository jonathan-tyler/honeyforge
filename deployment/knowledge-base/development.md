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

## Configure HoneyForge read access

Knowledge Base is disabled when none of these settings are present. To enable
it, set all three alongside the existing Attention settings:

- `KNOWLEDGE_BASE_SPACE_URL`: The private SilverBullet space URL, including its
  space prefix, for example `https://silverbullet.internal/notes`. Use HTTPS
  outside an isolated local network.
- `KNOWLEDGE_BASE_READER_TOKEN`: A SilverBullet HTTP API token for a dedicated,
  non-admin identity with `read` membership in only the intended private
  space. SilverBullet applies the identity's space permissions; the token
  itself does not encode a space or role. Do not use an admin token or a native
  MCP OAuth token.
- `KNOWLEDGE_BASE_CONTROL_TOKEN`: A separate HoneyForge bearer credential for the
  Control client. It must differ from the provider and both Attention credentials.

Control uses the existing `/mcp` endpoint. `search_knowledge_base` searches page
text and returns distinct note references. Pass a reference unchanged to
`read_knowledge_base_note` to read exact Markdown and the paths and media types
of existing relative Markdown images. The result does not include image bytes,
provider URLs, or provider credentials. The read tools distinguish refused
access, a missing note, and upstream unavailability. Attention clients keep
their existing tools and cannot call these read tools.

Search uses up to 40 provider hits before deduplicating. Provider responses are
limited to 1 MiB and notes can resolve up to 16 distinct local images.

## Verify HoneyForge over MCP

Use the private Podman setup above and `jq`. Start a new command workspace on
its own Podman bridge so the runner can temporarily attach it to the fixture's
internal network. Do not publish command workspace ports.

```sh
config="$PWD/.devcontainer/knowledge-base/devcontainer.json"
subject="knowledge-base-$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')"
"$KB_ENGINE" network create --label "local.knowledge-base.dev=$subject" "$subject"
override="$(mktemp)"
jq --arg network "$subject" '.runArgs += ["--network=" + $network]' "$config" > "$override"
devcontainer up --workspace-folder "$PWD" --config "$config" --override-config "$override" \
  --docker-path "$KB_ENGINE" --docker-compose-path /usr/sbin/podman-compose \
  --id-label "devcontainer.local_folder=$PWD" --id-label "local.knowledge-base.dev=$subject"
rm -- "$override"
```

Use the full `containerId` from `up` as `container`. In that workspace, install
the project's pinned `uv` and locked dependencies, then run the proof from the
host:

```sh
"$KB_ENGINE" exec --workdir "/workspaces/$(basename "$PWD")" "$container" sh -ec '
  python3 -m pip --isolated install --user --require-hashes \
    -r .devcontainer/attention-inbox/uv-requirements.txt
  export PATH="$HOME/.local/bin:$PATH"
  "$HOME/.local/bin/uv" sync --locked
'
python3 -B deployment/knowledge-base/verify_mcp.py "$container"
```

The runner provisions a synthetic reader, checks SilverBullet's access
boundaries, exercises the running HoneyForge endpoint with a FastMCP client,
then independently reads back the notes, decoy, and image from the fixture
volume. It removes its fixture container, network, and volume. Stop the command
workspace separately and remove its dedicated bridge:

```sh
"$KB_ENGINE" stop "$container"
"$KB_ENGINE" network disconnect "$subject" "$container"
"$KB_ENGINE" network rm "$subject"
```
