# Dispatch submission and inspection

Use Dispatch to submit fixed instructions at an exact source commit and inspect
intake. FastMCP over stdio is the only server: the HTTPX client sends outbound
requests to Forgejo through a private gateway. Dispatch does not run workers,
collect results, or manage retention.

## Run over stdio

From `dispatch/` in the prepared [project environment](development.md), have the
MCP client launch the following command over stdio:

```sh
HONEYFORGE_DISPATCH_CONFIG=/operator/dispatch.json .venv/bin/honeyforge-dispatch
```

For clients that configure the executable and environment separately, use the
absolute path to `.venv/bin/honeyforge-dispatch` and set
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
label requests dispatch; the trusted worker it refers to is configured outside
this service. Callers select a configured source ID, not a URL or worker.
The issue body includes the submitted instructions, so only submit text
appropriate for readers of that repository.

If startup reports a settings or storage failure, check the settings file path,
JSON values, and access to the database and its parent directory.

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
- `get_assignment` reports `waiting` only when the dispatch label is observed;
  otherwise the state is `unknown`. `not_found` means the ID is absent from
  local storage; `unavailable` means storage could not be checked.
- `get_assignment_result` defaults to `summary`. For a known ID, every view
  reports source and result packet availability separately as `not_ready`.
  There is no completed empty report or file list, and result cursors are
  rejected. The service does not confirm stop or set a retention deadline.

Keep the returned ID, including after a `partial` or `unknown` outcome, and
inspect it before considering another submission. Inspection does not repair or
retry writes. Submitting again can duplicate work, and editing the issue does
not change the original stored instructions.
