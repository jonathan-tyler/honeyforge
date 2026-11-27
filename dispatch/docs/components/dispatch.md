# Dispatch component internals

The [public Dispatch surface](../../src/honeyforge_dispatch/components/dispatch/__init__.py)
exposes operations and data contracts to the MCP driver. Core owns policy and
ports; private infrastructure implements the ports. The
[composition module](../../src/honeyforge_dispatch/composition.py) selects the
component-owned factory. Import Linter checks private imports, factory access,
and dependency direction in the static import graph, including type-only
imports. It does not provide runtime access control or cover computed imports.

## Forgejo gateway

The [stdio launcher](../../src/honeyforge_dispatch/main.py) owns the HTTPX client
for the lifetime of the server. It disables ambient HTTPX environment settings
and transport retries. The private
[Forgejo gateway](../../src/honeyforge_dispatch/components/dispatch/_infrastructure/forgejo_assignment_gateway.py)
uses that client for commit and issue operations against the configured Forgejo
instance, without following redirects. It makes no retry after an uncertain
write: a lost response does not establish that Forgejo made no change.

## SQLite records

The [SQLite adapter](../../src/honeyforge_dispatch/components/dispatch/_infrastructure/sqlite_assignment_records.py)
stores the original source, commit, and instructions under a local assignment
ID before issue creation. The issue binding can be recorded later without
changing those inputs. A new database is created with mode `0600`; existing
permissions are not changed. Reads use read-only SQLite connections. The records
preserve identity through uncertainty and restart; they do not deduplicate requests.

## Source catalog cursors

The [source catalog](../../src/honeyforge_dispatch/components/dispatch/_core/source_catalog.py)
pages up to 50 sources in source-ID order. Its signed cursors bind an offset
to the catalog snapshot and expire 15 minutes from the start of paging, not
15 minutes from the previous page. A restart changes the signing key, so even
an unexpired cursor cannot continue against a new catalog instance.
