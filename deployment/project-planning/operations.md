# Operate an isolated OpenProject workspace

OpenProject Community 17.9.8 slim serves the browser and API at
`http://127.0.0.1:18080` on the runtime host. PostgreSQL 17.12 and attachments
use separate named stores. Do not forward the loopback port or enable external
mail, storage, collaborative editing, or remote integrations.

Use [the disposable proof guide](proof/verification.md) for offline authoring
checks or to exercise runtime behavior without touching deployment data.

## Prerequisites

Use a dedicated `linux/amd64` host or VM with local rootless Podman, Netavark,
the `rootlessport` bridge forwarder, and an installed `podman-compose` on the
runtime user's `PATH`. The lifecycle calls this executable directly without a
fallback. Record the path (`command -v podman-compose`) and reported version
(`podman-compose version --short`). A successful version query is only a
preflight; use the [disposable runtime cases](proof/verification.md#prepare-a-disposable-runtime-host)
to validate the exact revision with that host and provider. Use the same
unprivileged account and its `XDG_RUNTIME_DIR` throughout. The host needs Bash,
`flock`, `nsenter`, `timeout`, `curl`, `ip`, and `nft`. The kernel must permit rootless
user and network namespaces and support inet nftables and conntrack. No
`sudo`, engine socket, or host firewall modification is needed. The project
Dev Container is for authoring only; do not run the deployment inside it.

Preload the `linux/amd64` platform manifests pinned in [openproject.compose.yaml](openproject.compose.yaml):

```sh
podman pull --platform linux/amd64 \
  docker.io/openproject/openproject@sha256:559e8ff55b2e6708fb7b5e14a8a0dcef54903fa7b5e768e9dc4d7a4ce046e931
podman pull --platform linux/amd64 \
  docker.io/library/postgres@sha256:e711be2c7ff64c9eb8883fc87571621be6caa2f943d825a49e5d20ac5b0221d7
```

For offline use, transfer the repository digests intact and verify that both
exact references resolve in the runtime user's local Podman store. Do not
substitute the parent tag/index or configuration ID. Startup never pulls images.

## Initialize and replace

Run commands from `deployment/project-planning` (relative to the Git root).
The standalone [Compose file](openproject.compose.yaml) is not included by the
repository's shared deployment. Use `deploy` to apply the network policy
before starting OpenProject.

Create a new secret directory once. Keep it and
its enclosing directories outside the checkout. Do not regenerate credentials
for an existing installation:

```bash
umask 077
secrets="$HOME/.config/honeyforge/openproject"
mkdir -p -- "${secrets%/*}"
mkdir -m 0700 -- "$secrets" || exit
for name in postgres-password postgres-admin-password bootstrap-password health-password; do
  openssl rand -hex 32 >"$secrets/$name" || exit
  chmod 0444 "$secrets/$name" || exit
done
openssl rand -hex 64 >"$secrets/rails-secret" || exit
chmod 0444 "$secrets/rails-secret"
```

The secret directory is `0700`; the assigned read-only file mounts let the
unprivileged image users read only their own inputs. Keep these files out of
command arguments, logs, and version control. Back them up separately.

1. `bash deploy init` creates new labeled PostgreSQL and assets stores, seeds
   basic OpenProject data (not demo projects), and waits for the login page.
   PostgreSQL uses a dedicated non-superuser application role. `init` refuses
   to overwrite existing stores. If initialization fails, inspect the partial
   stores before deciding whether to retain them; do not simply rerun `init`.
2. Sign in on the host as `admin` with the bootstrap password. Change the
   password, then remove `bootstrap-password`. Create a private project and
   issue user API tokens through **My account → Access tokens** as needed.
3. `bash deploy down` stops and removes containers and the project bridge but
   retains the stores. `bash deploy up` replaces the containers, reapplies
   policy, and reuses the stores without reseeding. Containers do not start
   themselves after a host restart. Keep backups of PostgreSQL and attachments
   (`/var/openproject/assets/files`) and use the same settings on every command.

The optional overrides are `DURABLE_MEMORY_PROJECT` (default `memory`),
`DURABLE_MEMORY_PORT` (default `18080`, at least `1024`), and
`DURABLE_MEMORY_SECRETS` (default `$HOME/.config/honeyforge/openproject`). The
project's bridge uses `192.0.2.0/28`; run only one deployment or disposable check
at a time on a host where that range is free. Never join unrelated workloads to it.

## Isolation boundary

Do not start services with raw `podman-compose up`. The `deploy` entry point
starts just the two namespace keepers, loads deny-by-default inet rules inside
those namespaces through `podman unshare`, then starts the database and
OpenProject. If the namespace or nftables capability is unavailable, stop and
inspect the failure. Do not bypass the policy or grant capabilities to the app.

The private bridge has no default route or bridge DNS. PostgreSQL does not
publish any port. The app (including seed and worker) can start TCP only to
`192.0.2.6:5432`. The default rootless port-forwarder accepts TCP on the host's
IPv4 loopback and its namespace-local child connects to the UI at
`192.0.2.2:8080`. The rules accept that local TCP path, not traffic from a
bridge peer to the same port. IPv6 is not assigned on the bridge; unmatched
IPv4 and IPv6 traffic falls under the same default-drop policy. The Podman
operator is trusted and can change the deployment; these controls constrain
workloads, not the operator.
