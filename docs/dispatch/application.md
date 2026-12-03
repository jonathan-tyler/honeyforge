# Dispatch operations

Use Dispatch over MCP stdio to submit fixed instructions at an exact source
commit and inspect task state and outputs. A separate Forgejo Actions entrypoint
runs authorized work with the configured worker and returns commits and a
result packet independently.

## Run over stdio

Install the root `honeyforge` wheel in a Python 3.13 environment. It supplies
both Dispatch commands and does not require an Inbox service or Inbox settings.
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
label requests dispatch. Callers select a configured source ID, not a URL or worker.
The issue body includes the submitted instructions, so only submit text
appropriate for readers of that repository.

If startup reports a settings or storage failure, check the settings file path,
JSON values, and access to the database and its parent directory.

## Enable the Actions entrypoint

Use the repository's `dispatch-assignment.yml` workflow on the trusted dispatch
repository's default branch. Use a dedicated, restricted Forgejo Runner labeled
`dispatch`, and set its `runner.capacity` to `1`. Install the root `honeyforge`
wheel in the trusted Runner environment and keep the installed
`honeyforge-dispatch-actions` executable on its trusted command path. Do not
route other repositories' jobs or user-modifiable workflows to this Runner. The
workflow does not check out caller code or interpolate issue text into a command.

Set `HONEYFORGE_DISPATCH_CONFIG` outside the workflow. Use the same private,
persistent SQLite database for MCP and the Actions entrypoint. Keep one database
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

`git_username` is needed for source readback; MCP does not need an `execution`
block. Allow only Forgejo actor IDs authorized to apply the dispatch label,
including the intake token's actor if intake requests dispatch. Use only
permitted personal source copies. In addition to intake permissions, the Actions
token needs read and branch-creation access to these copies and package write
access under the dispatch repository owner. MCP readback needs source and
package read access. Keep all operator settings and credentials outside the
worker. An issue with no durable binding from intake (including a legacy entry
without a repository binding) is inspectable but cannot start work.

Create `storage` as a private persistent directory owned by the entrypoint user.
The command is a trusted launcher, **not** a command from the issue or source.
Dispatch appends `--checkout`, `--instructions`, and `--packet` with absolute
paths and invokes it from the private checkout. The launcher must enforce the
worker's isolation: expose only the checkout, read-only instructions, and its
writable packet/home; do not expose the spool, database, operator settings, job
credentials, service socket, or agent forwarding. Do not use a direct,
same-user process to run untrusted work. The launcher itself is not supplied by
Dispatch.

Have the worker put UTF-8 `report.md` and supporting regular files in the packet
directory and commit source changes to its checked-out `HEAD`. The launcher
returns `0` (success) or `10` (task failure) only after it has confirmed the
worker stopped; other exit statuses do not confirm stop. Dispatch requests stop
on a ten-minute task timeout or cancellation but does not infer a confirmed
stop from the request. Redelivery cannot launch the same issue again.

## Interpret observations

Discover the schemas and descriptions using MCP tool listing:

- `get_dispatch_options` lists permitted sources and describes the configured
  worker. Pass `next_cursor` unchanged to continue; restart discovery if the
  cursor is rejected.
- `submit_assignment` takes a source ID, full commit ID, and fixed instructions.
  `submitted` confirms issue creation and the dispatch request, not worker start.
  `partial` means the issue is known but dispatch is unconfirmed; `unknown`
  means issue creation is uncertain; `rejected` means no issue creation was
  attempted.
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

After confirmed completion, the local source is kept for at least three days
and the packet for at least seven days, including after publication failure.
An unconfirmed stop withholds cleanup and has no retention deadline. When a
deadline passes, local recovery is `expired`; that does not prove data was
deleted and does not expire published refs.
Dispatch has no automated expiry cleanup or public repair tool. Keep claim
records even if local output is removed; deleting or restoring the database
from an older copy can destroy replay protection.

Keep the returned ID, including after a `partial` or `unknown` outcome, and
inspect it before considering another submission. Inspection does not repair or
retry writes. Submitting again can duplicate work, and editing the issue does
not change the original stored instructions.
