# Dispatch submission and inspection

The independent dispatch application accepts fixed instructions at an exact
source commit and observes intake through four MCP tools. It does not execute
tasks, run a model, publish output or expire local data. It has no UI dependency.

## Run over stdio

Inside the dispatch development environment, run from `dispatch/`:

```sh
uv sync --locked --python python3.13
HONEYFORGE_DISPATCH_CONFIG=/operator/dispatch.json .venv/bin/honeyforge-dispatch
```

The descriptive executable is a project-scoped MCP launcher, not a short shell
navigation command. Invoke it from its environment rather than installing a
global shortcut or shadowing another executable. No global name reservation is
claimed.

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

The parent of `database` must already exist on persistent, operator-controlled
storage. New databases are created with mode `0600`. Secure existing databases,
the settings file, backups and parent directories yourself. Preserve this SQLite
database across restarts: it owns each assignment's original source, commit and
instructions, plus its known issue binding. It is not a request-key registry;
every deliberate submission receives a new identity. Losing the database loses
the service's authoritative local identity and original-input records.

The source repositories, issue repository and dispatch label must already exist.
The configured label is the sole dispatch request mechanism. Configure its
trusted worker separately; a successful label request is not worker-start proof.
The token needs read access to permitted source commits and issue read/create/
label access to the dispatch repository. HTTPS is required except on loopback
for controlled tests. No redirects, ambient proxy credentials or HTTP retries
are used by the stdio launcher. Operators control all repositories and settings;
MCP callers cannot supply URLs, profiles, commands, images or worker overrides.

## Interpret observations

Discover the schemas and descriptions using MCP tool listing:

- `get_dispatch_options` returns permitted IDs, descriptions and one worker.
- `submit_assignment` preserves input before its only issue-create attempt and
  then applies the configured dispatch label. `submitted` confirms both requests;
  `partial` retains a known issue with unconfirmed dispatch; `unknown` cannot
  establish create; `rejected` attempted no issue-create write. An opaque local
  identity remains inspectable even when the remote create response is lost.
- `get_assignment` observes the dispatch label as `waiting`; remote failure,
  invisibility, deletion or unconfirmed create yields `unknown`, never fabricated
  task activity or completion. Local authoritative absence is `not_found`;
  inaccessible storage is `unavailable`.
- `get_assignment_result` defaults to `summary`. All views report output as
  `not_ready`, without completed-empty `text` or `files`. There is no output
  collector, arbitrary-file read or download path.

Reads never retry writes or repair state. A deliberate second submission can
duplicate work, even after `unknown`. Keep the returned identity and inspect it
instead of treating uncertainty as permission to resubmit. Issue-body edits do
not update the original stored instructions.

Source discovery pages contain at most 50 entries. Cursors bind the catalog
snapshot and expire after 15 minutes or service restart; pass them unchanged.
There are no result-page cursors until output exists, so supplied result cursors
fail clearly. The future output contract limits pages to 16 KiB UTF-8 report
text or 50 file entries, full reports to 256 KiB, and packets to 20 MiB/256 regular
files. This application does not collect or publish those outputs.

Source and packet availability are separate observations, not claims about local
files or attempted upload. Unknown optional values are omitted. Stop remains
unconfirmed: cleanup is withheld and no retention deadline is asserted. Future
retention starts only after confirmed completion/stop; expiry alone cannot prove
physical deletion or total loss.

## Component boundaries and checks

The MCP adapter calls only the public Dispatch component. Composition validates
settings and selects its restricted factory; that factory constructs private
Forgejo/SQLite adapters behind core-owned ports. Import Linter enforces private
core/infrastructure, restricted construction and inward dependency direction,
including type-only imports. Python underscores are not runtime access control;
computed dynamic imports are outside the static graph's proof.

Run the independently selectable checks from `dispatch/`:

```sh
.venv/bin/ruff format --check src tests architecture
.venv/bin/ruff check src tests architecture
.venv/bin/basedpyright
.venv/bin/lint-imports --no-cache
.venv/bin/pytest -q --basetemp ../output/dispatch-tests
uv pip check --python .venv/bin/python
```

Tests use real FastMCP requests and a counted `ForgejoSubstitute` HTTP transport,
not mocked component operations. Durability uses an independent SQLite input
comparison; read-only checks compare database bytes and count remote effects.
Architecture fixtures run the actual import checker on disposable valid/invalid
package copies. These prove controlled behavior, not live Forgejo or Runner
compatibility. Before deploying, verify the configured Forgejo version's issue,
Git commit and label endpoints and separately configure its worker.

For regular-wheel verification outside the source tree, build wheel and sdist,
install the wheel with its declared dependencies into a fresh Python 3.13
environment under repository-root `output/`, and run `tests/` with that
environment's pytest. Do not use an editable install or add `src/` to PYTHONPATH
for this check. Architecture fixtures use the development environment separately.
