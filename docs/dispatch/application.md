# Dispatch operations

Use Dispatch over MCP stdio to submit fixed instructions at an exact source
commit and inspect task state and outputs. A separate installed supervisor
handles authorized Forgejo Actions deliveries. It runs the configured Host/VM
worker by default, with no container engine required, or can enter a configured
local Podman Dev Container. It returns commits and a result packet independently.

## Run over stdio

Install the root `honeyforge` wheel in a Python 3.13 environment. It supplies
the Dispatch commands and does not require an Inbox service or Inbox settings.
For a source checkout, see the [development guide](development.md).

Have the MCP client launch the installed command over stdio:

```sh
HONEYFORGE_DISPATCH_CONFIG=/operator/dispatch.json honeyforge-dispatch
```

For clients that configure the executable and environment separately, use the
absolute path to the installed `honeyforge-dispatch` executable and set
`HONEYFORGE_DISPATCH_CONFIG` to the operator settings file.

## Configure intake

The operator settings file is separate from caller inputs. Keep it and its
token private; never commit it. Its shape is:

```json
{
  "base_url": "https://forgejo.example.org",
  "token": "operator-provided-token",
  "database": "/operator/state/dispatch.sqlite3",
  "dispatch_repository": "operator/dispatch",
  "dispatch_label": 7,
  "worker_description": "Fixed trusted worker, dispatch request only",
  "host_vm": "dispatch-vm",
  "sources": [
    {
      "source_id": "personal-copy",
      "description": "Permitted personal source copy",
      "repository": "operator/source-copy"
    }
  ]
}
```

Put `database` in an existing, private directory on persistent storage. Keep
the database and its backups private and preserve them across restarts; the
Forgejo issue is not a substitute for the local record.

Create the permitted source repositories, issue repository, and dispatch label
in Forgejo before use. Use an HTTPS Forgejo URL (loopback HTTP is allowed for
controlled tests). Grant the token read access to permitted source commits and
permission to read, create, and label issues in the dispatch repository. The
label requests dispatch. Callers select a configured source ID and may select
an enabled execution ID. They cannot supply a URL, path, image, command, or credential.
Use the same `host_vm` identifier for intake and the supervisor. The default is
`host-vm`. Change the identifier when rebinding to a different execution
destination; a queued assignment will not run against a different identifier.

Intake stores the accepted source, instructions, execution choice, and
authorized result ref privately. It publishes the exact frozen input document
to `dispatch-input/<assignment-id>/input.json` in the dispatch owner's Generic
Package Registry before requesting dispatch. The intake token needs package
write and read access. Restrict access to the issue repository and the input
packages: both contain the submitted text. Intake never retries an unconfirmed
upload. The supervisor only runs work when the submitted package was confirmed
and is still readable and byte-identical to the private binding.

If startup reports a settings or storage failure, check the settings file path,
JSON values, and access to the database and its parent directory.

## Enable the Host/VM supervisor

Use the repository's `dispatch-assignment.yml` workflow on the trusted dispatch
repository's default branch. Use a dedicated, restricted Forgejo Runner labeled
`dispatch`, and set its `runner.capacity` to `1`. Install the root `honeyforge`
wheel in the trusted Runner environment and keep the installed
`honeyforge-dispatch-actions` executable on its trusted command path. Do not
route other repositories' jobs or user-modifiable workflows to this Runner. The
workflow does not check out caller code or interpolate issue text into a command.

For an Actions-only candidate, see the [Linux bundle build](development.md#build-the-linux-actions-bundle).
Verify the archive hash before unpacking. Keep the directory together and use the
executable by absolute path from trusted storage. The bundle contains Python and
its runtime libraries; it does not contain Git, the isolation launcher, MCP, or
retention. It targets Linux x86-64 with the glibc loader (built with glibc 2.43),
not musl or a statically linked Linux target. Verify it on the target host before
substituting it for the wheel's Actions command. Use the same settings and event
environment either way.

Set `HONEYFORGE_DISPATCH_CONFIG` outside the workflow. Use the same private,
persistent SQLite database for MCP and the installed supervisor. Keep one database
per dispatch repository/origin. Extend the Runner's operator settings with:

```json
{
  "git_username": "dispatch-bot",
  "execution": {
    "authorized_actors": [23],
    "storage": "/operator/task-spool",
    "command": ["/operator/bin/run-isolated-task"]
  }
}
```

`git_username` is needed for source readback. Host/VM-only MCP intake does not
need an `execution` block; the local Dev Container choice requires it.
Allow only Forgejo actor IDs authorized to apply the dispatch label,
including the intake token's actor if intake requests dispatch. Use only
permitted personal source copies. The supervisor token needs read and
branch-creation access to these copies, input package read access, and result
package write access under the dispatch repository owner. MCP readback needs
source and package read access. Keep operator settings and credentials outside
the worker. Existing issues without a confirmed frozen input remain inspectable
but cannot start work. Finish any such queued work before upgrading; relabeling
does not backfill a frozen input.

Create `storage` as a private persistent directory owned by the entrypoint user.
The command is a trusted launcher, **not** a command from the issue or source.
Dispatch appends `--checkout`, `--instructions`, and `--packet` with absolute
paths and invokes it from the private checkout. The launcher must enforce the
worker's isolation: expose only the checkout, read-only instructions, and its
writable packet/home; do not expose the spool, database, operator settings, job
credentials, other attempts, service socket, or agent forwarding. Configure a
launcher installed outside any worker-writable path. Do not use a bare
same-user process to run untrusted work: a clean environment and private file
modes do not establish isolation. Dispatch supplies the supervisor and process
adapter, not the operator's isolation launcher.

Have the worker put UTF-8 `report.md` and supporting regular files in the packet
directory and commit source changes to its checked-out `HEAD`. The launcher
returns `0` (success) or `10` (task failure) only after it has confirmed the
worker stopped; other exit statuses do not confirm stop. Dispatch requests stop
on a ten-minute task timeout or cancellation. It gives the owned process group
a short grace period before forcing shutdown. That cleanup does not attest to
the stop of a worker outside the group, so Dispatch withholds collection.
Redelivery cannot launch the same issue again.

## Enable a local Podman Dev Container choice

Keep the Host/VM settings above. Add this top-level object to the Dispatch
settings used for intake and supervision:

```json
{
  "local_dev_container": {
    "execution_id": "local-podman",
    "cli": "/usr/local/bin/devcontainer",
    "podman": "/usr/bin/podman",
    "config": "/operator/devcontainer.json",
    "command": ["/opt/dispatch/develop"]
  }
}
```

Use a distinct execution ID. Remove the object to disable the choice; give
a different ID to a replacement workspace or entrypoint so previously queued
work cannot use it. Intake needs the settings but does not contact the engine.
The installed `honeyforge-dispatch-actions` supervisor checks for the configured
tools and local rootless Podman before claiming a selected container attempt.
Neither intake nor the supervisor substitutes Host/VM for an unavailable choice.

On the trusted runner, install the Dev Container CLI with Node on its command
path and configure local rootless Podman for the supervisor user. Keep the
config, CLI, and preloaded worker image under operator control, outside the
task checkout and spool. The CLI receives the attempt checkout as its workspace
and this external config explicitly. Use a trusted image with a nonroot task
user that can write to the checkout, home and packet binds through the
rootless user namespace. Do not use source-controlled lifecycle hooks, Features,
or external mounts. Disable automatic vendor/subscription mounts for this
runner's Podman environment before enabling the choice.

Example `/operator/devcontainer.json` for a preloaded worker image:

```json
{
  "image": "localhost/dispatch-worker:local",
  "workspaceFolder": "/workspaces/task",
  "workspaceMount": "type=bind,source=${localWorkspaceFolder},target=/workspaces/task",
  "containerUser": "nonroot",
  "remoteUser": "nonroot",
  "overrideCommand": true,
  "updateRemoteUserUID": false,
  "userEnvProbe": "none",
  "runArgs": ["--userns=keep-id", "--security-opt=no-new-privileges", "--restart=no"],
  "mounts": [
    "type=bind,source=${localWorkspaceFolder}/../instructions,target=/run/dispatch/instructions,readonly",
    "type=bind,source=${localWorkspaceFolder}/../packet,target=/run/dispatch/packet",
    "type=bind,source=${localWorkspaceFolder}/../home,target=/run/dispatch/home"
  ]
}
```

Install the fixed task entrypoint at the configured absolute **container**
path. It receives the same `--checkout`, `--instructions` and `--packet`
interface as Host/VM, with container paths and the attempt home as `HOME`.
It uses the same `0`/`10` convention and must write and commit outputs before
returning. The supervisor uses `devcontainer up` then `devcontainer exec` for
the exact owned container ID. It verifies the actual Podman OCI mount plan
before entry and observes that same ID stopped before collecting any outputs.
Do not mount a runtime socket, the settings, credentials, the spool, the
database, or other attempts. Do not configure restart policies, privilege,
host namespaces, or mount propagation back to the host.

If launch or entry fails, inspect the attempt rather than resubmitting it.
A launch that does not reach entry cannot publish outputs; a stopped entry
error is failed, and unconfirmed stop withholds collection and retention.
Keep stopped containers out of service. Remove them by exact ID under the
operator's container lifecycle policy; Dispatch does not prune containers.

## Interpret observations

Discover the schemas and descriptions using MCP tool listing:

- `get_dispatch_options` lists permitted sources, configured `executions`,
  and `default_execution_id`. Pass `next_cursor` unchanged to continue; restart
  discovery if the cursor is rejected.
- `submit_assignment` takes a source ID, full commit ID, fixed instructions, and
  optionally a discovered `execution_id`. Omission selects Host/VM.
  `submitted` confirms issue creation and the dispatch request, not worker start.
  `partial` means the issue is known but input publication or dispatch is
  unconfirmed; `unknown` means issue creation is uncertain; `rejected` means no
  issue creation was attempted.
- `get_assignment` reports task state, stop confirmation, and independent source
  and packet availability. `finished` describes task execution, not output
  arrival. `not_found` means the ID is absent from local storage;
  `unavailable` means storage could not be checked.
- `get_assignment_result` defaults to `summary`. For a verified published packet,
  `report` reads UTF-8 text in pages of up to 16 KiB and `files` lists up to 50
  regular files per page. File references identify the packet ZIP; `path`
  identifies the member under `files/`. Follow `next_cursor` without changing
  views. Restart the view if a cursor is expired or rejected.

Source commits are returned on a separate `dispatch/` branch in the personal
copy. The separate ZIP in Forgejo's Generic Package Registry includes a receipt
binding it to the same attempt and pinned input. A local checkout or an upload
request alone does not establish availability.

After confirmed stop, Dispatch keeps the checkout and private Git copy for at
least three days and the local packet and uploaded artifact for at least seven,
including after publication failure. An unconfirmed stop withholds cleanup and
has no deadline. Expiry does not remove published Git refs, so a report may still
name a commit whose unpublished copies are no longer recoverable. A deadline is
not proof of deletion: inspection distinguishes surviving, expired, and unknown
copies, and can return known receipts even when content is unavailable.

Keep claim records even after cleanup. Deleting the database or restoring an
older copy can destroy replay protection. There is no MCP cleanup or repair tool.

Keep the returned ID, including after a `partial` or `unknown` outcome, and
inspect it before considering another submission. Inspection does not repair or
retry writes. Submitting again can duplicate work, and editing the issue does
not change the original stored instructions.

## Schedule retention maintenance

The `honeyforge-dispatch-retention` command is for a trusted scheduled Actions
job on the same dedicated, capacity-one runner and Dispatch repository as
assignment execution. It does not require checking out caller code. No schedule
is installed by default. Bind the same private spool and database, set
`HONEYFORGE_DISPATCH_CONFIG` through the runner, and set these job step values
from the trusted Actions context:

```yaml
env:
  DISPATCH_MAINTENANCE_EVENT: ${{ forgejo.event_name }}
  DISPATCH_MAINTENANCE_REPOSITORY: ${{ forgejo.repository }}
run: honeyforge-dispatch-retention
```

Use Linux private storage with user extended attributes. Maintenance only
removes registered local copies with matching filesystem identity and ownership
markers. Pre-existing workspaces without those markers and replaced, moved, or
mounted targets may require operator investigation; do not infer ownership from
a path or add markers to force cleanup.

Forgejo's Generic Package file DELETE cannot require a matching digest. Set
`execution.exclusive_packet_namespace` to `true` only after ensuring that no
other job, user, or automation can add, replace, or delete files in the
owner's `dispatch-result` package namespace while Dispatch operates. Use the
same serialized runner for publishing and maintenance. The maintenance token
must be authorized for exact file deletion there. Without that exclusive binding,
local cleanup can run but uploaded copies are left alone. Review the maintenance
summary's `deferred` count and compare MCP observations to the named storage;
do not treat an expired deadline as proof that any copy is gone.
