# Verify an isolated OpenProject deployment

Work from `deployment/project-planning` (relative to the Git root). Use the
repository's Dev Container for offline authoring, and a dedicated disposable
Podman host for the four runtime cases. Offline checks cannot establish live
permissions, network isolation, persistence, or cleanup.

## Check without an engine

From the socket-free Dev Container on Linux/amd64, check lifecycle preflight
and guard behavior as an unprivileged user:

```sh
bash proof/check-lifecycle
```

The check runs `deploy` with synthetic inputs and fake tools. Its exit and
call-order assertions do not establish runtime-provider compatibility.

```sh
bash proof/check-startup-namespace
```

This check runs the egress startup path with a recording substitute for the
engine and synthetic namespace observations. It verifies that missing, malformed
or differing observations stop before egress route checks or workload startup,
and that a match reaches the first egress route check. It does not observe real
namespace attachment.

```sh
bash proof/check-case-selection
```

This check invokes the proof runner for each selector and `all` with controlled
external commands. It checks dispatch, fixture use, host and receiver failures,
and whether the runner accepts only the same active job attempt before and
after the namespace checks. It does not exercise the real provider or any
proof resource.

In the socket-free Dev Container, run the probe unit tests with the workspace
Python. They use disposable loopback sockets; they do not start OpenProject:

```sh
../../.venv/bin/python -m unittest discover -s proof/network-isolation -p test_probe.py
```

To check Compose wiring offline, render `openproject.compose.yaml` with an
available `podman-compose` parser in dry-run mode. Use synthetic inputs and an
unusable engine path:

```sh
DURABLE_MEMORY_PROJECT=opconfig DURABLE_MEMORY_PORT=19080 \
  DURABLE_MEMORY_SECRETS=/nonexistent/openproject \
  podman-compose --dry-run --podman-path /dev/null --env-file /dev/null \
  -p opconfig -f openproject.compose.yaml --profile runtime --profile bootstrap config
```

Render the combined configuration by adding `-f proof/openproject.test.compose.yaml`
after the provider file and `--profile checks` before `config`. Keep the
provider file first: the overlay's bind sources are relative to its directory.
The overlay adds a read-only fixture to the worker without replacing its
existing mounts or changing the provider's ports, private bridge or stores.
A successful parse does not demonstrate runtime-provider compatibility.

## Prepare a disposable runtime host

Use the [deployment prerequisites and pinned provider images](../operations.md#prerequisites).
Use the runtime host's installed `podman-compose`. Record the checkout's full
Git revision, the executable path (`command -v podman-compose`), and the
reported version (`podman-compose version --short`) with the run. The runtime
cases validate only that revision on that host with that provider, not other
provider versions or environments. An offline check does not replace the run.

Also provide `openssl`, `jq`, `ip`, `ss`, and a free UI port. For ingress,
egress, and replacement (including `all`), the host must have no PostgreSQL
listener on `5432`. Ingress observes the host's configured non-loopback IPv4
addresses and IPv6 where present; it does not need a configured receiver
address. Reserve `198.18.21.0/28` and `198.51.100.0/28` for the disposable peer
and simulated-public targets. Do not use a public service or add a route to the
deployment namespace.

Prebuild the test-only image during acquisition with registry and package access.
Load it into the disposable runtime user's store as follows:

```sh
podman build --platform linux/amd64 \
  -t localhost/honeyforge/openproject-checks:playwright-1.65.2 proof/
```

Probes use the image's Python and release-matched Chromium. They do not need
host Python, a host browser, or an engine socket. Use no deployment credentials
or stores; the runner creates its own synthetic files and project.

## Select and run a case

```sh
export DURABLE_MEMORY_DISPOSABLE=1
bash proof/run permissions
bash proof/run ingress
bash proof/run egress
bash proof/run replacement
# Or run all four on one stack:
bash proof/run all
```

- `permissions`: sign in through the real host-loopback UI and read, create and
  update a private work package through API v3. Read the record back after
  anonymous, read-only and unrelated-project denial checks.
- `ingress`: verify the actual loopback listener and publication. Require TCP
  denial through the non-loopback and unrelated peer origins, including direct
  app and database IPv4 and host IPv6 where configured. An HTTP authorization
  failure does not count as TCP denial.
- `egress`: inspect the keeper namespaces before workload startup, then observe
  default-deny policies and routes directly in the web, worker, and database
  namespaces just after workload start, during the designated job attempt, and
  at steady state. A proof-only worker job issues a single bounded PostgreSQL
  sleep from its `perform` method. The runner requires the same GoodJob
  execution and active PostgreSQL statement before and after the job-phase
  namespace checks, the same worker process, and successful completion of
  that attempt. A missing, changed, or already finished observation fails the
  case. No unrelated job is gated.

  Observe private PostgreSQL TCP and a persisted API write. Pair TCP, UDP, and
  DNS route denials with independently reachable peer and simulated-public
  receivers, then distinguish route denials from firewall drops on the
  database link, including UDP port 53.
- `replacement`: replace both web and database containers without reseeding.
  Compare record and attachment identities, lock version and downloaded bytes,
  perform another write, and repeat the isolation probes.

The separate synthetic listener on the host and its refusal investigation are
not part of these cases. They do not require a host receiver, a fixed host
address, a free host receiver port, or a positive echo from the host. This does
not defer the host-origin checks against OpenProject and the unpublished
PostgreSQL service.

The [overlay](openproject.test.compose.yaml) keeps receivers and unrelated
peers off the private deployment bridge. The runner verifies teardown of
run-owned containers, networks and stores. Keep stdout as a run record; do
not publish raw logs or temporary credentials. A missing positive control,
inaccessible namespace or failed readiness check fails the run.

If the egress namespace check fails, it reports the expected keeper identity
and the observed probe identity, or why either is unavailable. Do not bypass the
check. Before repeating the full proof, use a separate disposable host run with
the same provider to compare the live one-shot probe's `/proc/<pid>/ns/net`
identity with the application keeper's. Also compare the keeper's process
identity with the inode of its inspected `SandboxKey`. This separates a wrong
attachment from a bad keeper reference or unusable probe output. Keep only
validated identities, command status, and the provider's network mode; verify
disposable resources were removed. This diagnosis does not replace any runtime
case or its teardown check.
