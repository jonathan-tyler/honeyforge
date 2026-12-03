# Attention inbox operations

The root `honeyforge` application's `attention-server` command accepts durable
publication through FastMCP and exposes HTTP inspection and explicit triage
through FastAPI. Presence, seen/actioned state and group importance never grant
approval or execution authority.

## Configure and run

Supply `ATTENTION_DB_PATH` as an absolute SQLite file path whose parent already
exists and is writable by the runtime user. There is no memory fallback. Keep the
database and its SQLite sidecar files on one persistent local volume, independent
of the checkout; network filesystems are unsupported. Each publication commits
group initialization and the new entry atomically with SQLite full synchronization.

Set distinct `ATTENTION_PUBLISH_TOKEN` and `ATTENTION_TRIAGE_TOKEN` values. Both
must be nonempty, printable ASCII without whitespace; use high-entropy generated
secrets. Send exactly `Authorization: Bearer <token>`. The publication grant works
only on `/mcp`; the triage grant permits HTTP inspection and updates. Neither grants
shell, filesystem or execution access. Missing, empty, equal or invalid grants
prevent startup. Do not publish credentials in shell history or logs.

`ATTENTION_ALLOWED_HOSTS` is a comma-separated exact Host-header allow-list,
including ports. Its default is `127.0.0.1:8080,localhost:8080,[::1]:8080`.
Set it explicitly for another loopback port or private container-network alias.
Wildcards are unsupported. All supplied Origin headers are rejected, including
same-host Origins. Forwarded headers do not establish trust. Access logs are
disabled and SDK diagnostics suppressed to avoid recording caller-controlled data.

Use rootless Podman and `podman-compose` for either entry. Supply the two grant
variables securely in the environment. Neither entry publishes a host port;
peers on its private project network use `http://attention:8080`. If peers use
another Host header, set `ATTENTION_ALLOWED_HOSTS` accordingly.

From the Git root, the shared entry runs only Attention Inbox:

```sh
podman-compose --in-pod=false -p honeyforge -f deployment/compose.yaml up -d --build
podman-compose --in-pod=false -p honeyforge -f deployment/compose.yaml down
```

From the Git root, the standalone entry does not require the shared Compose file:

```sh
podman-compose --in-pod=false -p attention-inbox \
  -f deployment/attention-inbox/compose.yaml up -d --build
podman-compose --in-pod=false -p attention-inbox \
  -f deployment/attention-inbox/compose.yaml down
```

Keep each entry's project name and its `data` volume across recreation. The
entries do not share state when run as separate projects; switching entries
is not a data migration. Do not use `down -v` for persistent state or print
rendered Compose configuration with live grant values.

Build and run manually from the Git root on a host with rootless Podman:

```sh
podman build --platform linux/amd64 -f deployment/attention-inbox/Containerfile \
  --target runtime -t attention-inbox:local .
podman volume create attention-data
# Set both token variables securely in this shell before invoking Podman.
podman run -d --name attention --read-only --cap-drop=ALL \
  --security-opt=no-new-privileges --publish 127.0.0.1:8080:8080 \
  --volume attention-data:/data \
  --env ATTENTION_PUBLISH_TOKEN --env ATTENTION_TRIAGE_TOKEN attention-inbox:local
podman stop attention
podman rm attention
```

The runtime uses UID/GID 65532. A new named volume inherits the image's writable
`/data` ownership; provision equivalent ownership for an existing or bind-mounted
data directory. Never expose the port on all host interfaces. No installer,
autostart or background lifecycle manager is provided. Recreate the container
with the same volume to retain state; removing the volume destroys its data.
For a portable stopped-service backup and empty-location restore, see below.

The image installs the root Python project from its lockfile into an independent,
noneditable virtual environment. It does not mount a development checkout.
The builder and runtime images use matching Hummingbird Python 3.13,
Linux/amd64 and glibc families. See the [Containerfile](../../deployment/attention-inbox/Containerfile)
for source identities and digests.
Refresh vulnerability/SBOM evidence for both bases and application dependencies
before deployment. Development image scans do not establish production clearance.

## Publish and inspect

Use an MCP Streamable HTTP client at `http://127.0.0.1:8080/mcp`. The only tool is
`publish_attention_item`. Required fields are `group_key`, `group_label`, `kind`
and `description`. Kinds are `question`, `approval`, `review`, `action`, `notice`.
Optional `source_label` and `context_path` default to null. Empty optional strings
remain empty. Paths and source attribution are inert caller text: no path is
opened, and attribution is not authenticated.

The returned `{item_id, received_at}` is a durable publication receipt, not proof
of human examination or approval. Every accepted call creates another entry,
including repeated identical calls. If a connection fails before a receipt is
observed, acceptance can be ambiguous: there is no retry key or deduplication.
Blind retries can create duplicates.

Required strings reject empty/whitespace-only input but retain accepted text
verbatim. Limits are UTF-8 bytes: key 256, label 1024, description 49152,
source label 1024, context path 4096. Invalid Unicode surrogates are rejected.
Canonical validated JSON includes all six fields including default nulls, sorted
keys, no inter-field whitespace, `ensure_ascii=False`, UTF-8 encoding and standard
JSON escaping. Its size must not exceed 65536 bytes. The complete HTTP body,
including MCP framing, is separately limited to 131072 bytes, even when streamed.
Unknown fields, incorrect types and invalid kinds are rejected, not coerced.

With the triage token, `GET /api/v1/snapshot` returns `{items, groups}` from one
consistent transaction. Entries in `items` order by UTC `received_at`, then
`item_id`; groups order by `group_key`. `GET /api/v1/items/{item_id}` returns the
full entry or HTTP 404 `{"error":"not_found"}`. Reads never consume or mutate.
New entries have `seen=false`, `actioned=false`; groups have `importance=medium`.
The first accepted group label is retained, even when later calls supply another
label. Different keys remain distinct even with equal labels.

Use the triage token for these JSON-body assignments:

```text
PUT /api/v1/items/{item_id}/seen       {"seen":true}
PUT /api/v1/items/{item_id}/actioned   {"actioned":true}
PUT /api/v1/groups/importance         {"group_key":"project/key","importance":"high"}
```

Seen accepts only boolean true and is one-way. Actioned accepts boolean true or
false and is reversible. Importance accepts `high`, `medium` or `low` for an
existing group. Repeating an assignment is idempotent; none is a toggle. Item
updates return the full committed entry, and importance updates return the full
committed group. Only the selected field changes. Unknown identities return 404
without creating anything. Unexpected/missing/duplicate fields, non-JSON bodies
and wrong types or values return 400 without mutation. Reads remain nonmutating.
Writes use one SQLite transaction, preserving other fields under overlapping
publication and triage. A successful response is sent only after commit.

MCP failures set `isError=true` and return structured `error` codes such as
`invalid_input`, `storage_unavailable` or `unknown_tool`, without a receipt.
HTTP errors use an `error` field: unauthorized 401, forbidden Host/Origin 403,
invalid input/protocol envelope 400, oversized body 413, storage failure 503.
Startup configuration/storage failure exits nonzero with `startup_failed`.
Errors omit entry text, submitted credentials and database exception details.

## Back up and restore stopped state

Stop the service and every other process using its database before either
operation. Retain ownership of the stopped service and exclusive control of all
source/target directories until verification ends. `--service-stopped` is an
operator acknowledgement, not a process detector or an online-backup guarantee.
Never use this procedure against running or production data as an experiment.

Resolve the actual configured `ATTENTION_DB_PATH` on its persistent volume; do not
substitute a checkout-relative default or forget its SQLite sidecars. Keep the
source volume intact and stopped. With Python 3.13 and SQLite, run the portable
helper from the Git root, using absolute paths visible to that
interpreter and a user with source read and destination write access:

```sh
# Stop the owned service first, e.g., podman stop attention.
# Set DB to the actual configured SQLite file in its mounted data location.
# Create private, empty directories outside the source data directory.
mkdir /absolute/private-backup /absolute/empty-restored-data
python3 deployment/attention-inbox/runtime/state_transfer.py backup --source-db "$DB" \
  --destination-dir /absolute/private-backup --service-stopped
python3 deployment/attention-inbox/runtime/state_transfer.py restore \
  --source-db /absolute/private-backup/attention.sqlite \
  --destination-dir /absolute/empty-restored-data --service-stopped
```

The helper opens the source read-only and uses SQLite's backup interface to
produce one self-contained `attention.sqlite`, retaining all accepted entries,
groups, labels, importance, identities, timestamps and markers. Do not copy just
the main file with ordinary filesystem tools: a retained journal/WAL may contain
accepted state. The helper rejects a missing/symlinked source, a symlinked or
missing target directory, and any nonempty target (including hidden files).
It never overwrites a destination database. Use canonical, privately controlled
locations without symlinked ancestors or concurrent directory changes. Store
backups with the same confidentiality as the original full entries and restrict
directory access; backup artifacts do not contain grant tokens from configuration.

For named volumes, run the same helper in a compatible maintenance/test image
with the stopped source mounted read-only at `/source` and an empty destination
volume at `/data`; `/source/attention.sqlite` must correspond to the configured
database. The runtime verification runner provides a complete disposable example.
Preserve source permissions and provision the restored data directory for the
runtime UID/GID 65532 before startup. Do not replace a nonempty live data volume.

Restart a service with `ATTENTION_DB_PATH` pointing to the restored file, then
compare its complete HTTP snapshot to the original pre-stop snapshot, including
IDs, times, all text, labels, importance and both markers. A deliberately nonempty
restore target must return `destination_not_empty` and remain unchanged. Keep the
original/backup until this observation passes. This procedure does not guarantee
online recovery, filesystem/volume-loss survival, cross-version migration, or
deployment readiness; test the intended SQLite/runtime/platform combination.

## Independently verify runtime behavior

Use a separate CI/CD Dev Container with a rootless bridge network and a writable
bind mount of the Git root. The ordinary [development container](development.md)
has no engine connection. Before entering the CI/CD environment, bind the
current user's existing rootless Podman 5.x socket at `/run/attention-podman.sock`
in that environment only. Set `ATTENTION_ENGINE_UID` to the current user's UID
and `ATTENTION_ENGINE_SOCKET_SOURCE` to the literal engine-side socket path.
Run from the Git root in a clean committed checkout; no host Python
environment is needed:

```sh
.venv/bin/python deployment/attention-inbox/runtime/engine.py
.venv/bin/python deployment/attention-inbox/runtime/verify_runtime.py --result <full-result-sha>
```

The runner builds runtime and test stages without cache, allocates uniquely named
disposable containers/network and retained synthetic storage, exercises official MCP and HTTP clients,
publication/triage concurrency, explicit assignments, access denial, validation,
injected publication/update failures, startup failure,
loopback-only host mapping, nonroot identity, safe logs and retained-volume
recreation and stopped-state backup/empty-target restore. It compares complete
public snapshots after original and restored restarts and refuses deliberately
nonempty restores before verifying both targets unchanged through HTTP. It removes
only its disposable subjects and network, retaining uniquely tagged images and
data/backup/restored volumes with inspectable identities. It uses synthetic records and
disposable grants, never production records or configured production grants.
The runner uses only the mounted Unix socket and validates the backing engine's
rootless identity before resource creation. Podman remote streams the local
repository-root build context, applying `.containerignore`; the engine does not need
the runner's checkout at the same absolute path. Storage helpers use engine-owned
named volumes, not runner-local bind paths. Git and ignored evidence writes remain
in the runner's own mounted checkout; it must be writable by its nonroot user.

Behavior, readiness and recovery probes run in sibling test containers on one
owned private network using `http://attention:8080`. The runner temporarily joins
that exact network and independently reads the service's public snapshot at its
engine-inspected network address, with the allowed `Host: attention:8080` and
synthetic reader grant. The result must equal the sibling snapshot. Cleanup
disconnects the runner before removing the owned network. It never assumes the
runner's loopback is the engine host's loopback. The published port remains
engine-host loopback-only and is inspected separately.
No subject gets the engine socket, privileged mode or a development checkout.
Retained volumes, stopped backup and restored snapshots are observed through
public operations; storage fault injection is isolated in maintenance siblings.

Application-level checks and authored configuration/runtime inputs alone do not
establish that the new CI/CD image builds or launches, that its socket is usable,
or that image/network/volume/recovery behavior passes. Run this command inside
the independently built/launched CI/CD configuration to obtain that evidence.

It asserts revision and clean-worktree stability and writes runtime identity,
snapshots, command timing/results and raw logs to `output/attention-inbox/runtime/`
at the Git root.
Inspect individual outcomes as well as the summary. Failed/interrupted engine
operations may require exact-name cleanup; never prune unrelated resources. Cleanup
attempts all recorded disposable resources even after a failure, records errors
and verifies their exact names absent. Retained images/state and reusable build
caches are not pruned. Inspect exact recorded container IDs and final states;
development-environment subjects are stopped and retained by their separate verifier.

For focused checks against an already prepared disposable service, build the
`test` stage and run it on that instance's private network with
`ATTENTION_TEST_URL=http://attention:8080`. It expects the runner's synthetic
credentials and hostname. The injected-failure case is separately selected by
the CI/CD runner; ordinary network tests do not manipulate SQLite themselves.

## Verify the shared deployment with disposable state

Use rootless Podman 5.x, `podman-compose` 1.5 or later, and Linux/amd64 image
support. From the Git root, choose a fresh lowercase `project` name beginning
with `inbox-proof-`. Verify that its containers, images, network and volumes do
not already exist. Do not reuse a live or standalone test project name or load
its environment file. The proof overlay selects baked-in synthetic grants and
mounts `proof-data` at `/data` instead of the base `data` volume. The service
and its proof client share only the internal network, with no host port or
engine socket.

```sh
inbox_proof() {
  case "${project:-}" in
    inbox-proof-?*) ;;
    *) return 2 ;;
  esac
  podman-compose --in-pod=false --env-file /dev/null -p "$project" --profile proof \
    -f deployment/compose.yaml -f deployment/compose.proof.yaml "$@"
}

inbox_proof build attention runner
inbox_proof up -d --no-build attention
inbox_proof run --rm --no-deps --entrypoint /opt/attention/bin/python \
  runner /checks/snapshot.py
```

The snapshot probe waits for readiness and should show an empty inbox. Run the
client on the same private network using the MCP SDK and HTTPX in the test
image. For an interactive Python client:

```sh
inbox_proof run --rm --no-deps --entrypoint /opt/attention/bin/python runner -i
```

Use `http://attention:8080` and the synthetic grants declared in the proof overlay:

1. Publish known synthetic content through `/mcp` with the disposable
   publisher grant and retain the `item_id` and `received_at` from the receipt.
2. Independently request `GET /api/v1/items/{item_id}` with the disposable
   triage grant. Compare the identity, receipt time and content, and verify the
   same request with the publisher grant returns HTTP 401.
3. Record the service container ID and its mounted `proof-data` volume by
   inspection. Stop and remove only that container without removing its
   volume, then run `inbox_proof up -d --no-build attention` again. Check for a
   new container ID on the same volume, wait for readiness, then repeat the
   same triage read and compare it to the original. Do not republish.

Stop/remove any proof-owned one-off clients before `inbox_proof down -v`.
Verify that the recorded project containers, network and volumes are gone.
Remove any retained proof-only image tags by recorded identity; never prune
unrelated resources. The standalone test procedure below uses a different
overlay and volume and does not establish this shared deployment behavior.

## Verify the standalone Compose entry with disposable state

From the Git root, use rootless Podman 5.x, `podman-compose` 1.5 or later,
and Linux/amd64 image support. Use a new project name for each proof and confirm
its containers, images, network and volumes do not already exist. Never combine
the test overlay with a live project name. Do not use a live environment file.
The overlay supplies the synthetic grants, replaces the runtime data mount with
the project-scoped `fixture` volume, and puts the service and runner on the same
internal network without a host port or engine socket. Explicitly disable pods
so the runner reaches the service by its network alias, not by shared loopback.

```sh
# Set project to a fresh lowercase name unique to this proof.
inbox_fixture() {
  podman-compose --in-pod=false --env-file /dev/null -p "$project" --profile test \
    -f deployment/attention-inbox/compose.yaml \
    -f deployment/attention-inbox/compose.test.yaml "$@"
}

inbox_fixture build attention runner
inbox_fixture up -d --no-build attention
inbox_fixture run --rm --no-deps --entrypoint /opt/attention/bin/python \
  runner /checks/snapshot.py
inbox_fixture run --rm --no-deps runner
inbox_fixture run --rm --no-deps --entrypoint /opt/attention/bin/python \
  runner /checks/snapshot.py
```

The first snapshot waits for readiness. The test entrypoint exercises installed
MCP and HTTP with separate grants. The final snapshot is a separate runner HTTP
request over the project network. Record its full response as the baseline for
the remaining checks. Inspect exact image IDs, service ID, network and volume
names before running maintenance commands. Do not substitute a guessed name for
an inspected source. Then verify the following independently:

1. Use the inspected test image with `--network none`, the fixture volume at
   `/data` and entrypoint `/opt/attention/bin/python` to run
   `/checks/storage_fault.py apply`. Run
   `inbox_fixture run --rm --no-deps -e ATTENTION_TEST_STORAGE_FAILURE=1 runner -k storage_failure`.
   The MCP error must contain no receipt, HTTP updates must return 503, and the
   public snapshot must be unchanged. Remove the triggers using the same helper
   with `remove`, including after a failed probe before reusing the fixture.
2. Restart the exact service container. Wait with the snapshot probe and compare
   the full JSON to the baseline.
3. Stop and remove the exact service container, leaving its volume intact. Run
   `inbox_fixture up -d --no-build attention` again, verify a new service ID on
   the same fixture volume, and compare the full snapshot to the baseline.
4. Stop the service. Use the test image offline with the stopped fixture volume
   mounted read-only at `/source` and a new private volume at `/data` to run the
   backup helper. Restore from the backup volume to another empty volume. Before
   either service restarts, verify restore refuses both nonempty targets (original
   and restored), as described in [Back up and restore stopped state](#back-up-and-restore-stopped-state).
   Verify the original and restored states in turn using the same runtime image
   and settings on the proof network. Each must match the full baseline snapshot.
5. Run the inspected runtime image in isolated, nonpublished one-off containers
   without using the fixture database. Verify missing, empty or equal grants, and
   distinct grants with `ATTENTION_DB_PATH=/missing/attention.sqlite`, each exit
   nonzero with `{"error": "startup_failed"}`.

Always stop/remove proof-owned one-off containers, including any manually started
restore subject, before `inbox_fixture down -v`. Check that only the disposable
project's containers, network and volumes were removed. Remove any separately
created backup or restore volumes and test images by recorded identity once
their evidence is captured; never prune unrelated resources.
