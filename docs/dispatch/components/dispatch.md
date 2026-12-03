# Dispatch component internals

The [public Dispatch surface](../../../src/honeyforge/components/dispatch/__init__.py)
exposes operations and data contracts to the MCP and Actions drivers. Core
owns policy and ports; private infrastructure implements the ports. The
[composition module](../../../src/honeyforge/dispatch/composition.py) selects the
component-owned factory. The root import policy checks private imports, factory
access, and dependency direction, including type-only imports, during wheel and
source builds. Static checks are not runtime access control.

## Forgejo gateway

The [stdio launcher](../../../src/honeyforge/dispatch/main.py) owns the HTTPX client
for the lifetime of the server. It disables ambient HTTPX environment settings
and transport retries. The private
[Forgejo gateway](../../../src/honeyforge/components/dispatch/_infrastructure/forgejo_assignment_gateway.py)
uses that client for commit and issue operations against the configured Forgejo
instance, without following redirects. It makes no retry after an uncertain
write: a lost response does not establish that Forgejo made no change.

## SQLite records

The [SQLite adapter](../../../src/honeyforge/components/dispatch/_infrastructure/sqlite_assignment_records.py)
stores the original source, commit, and instructions under a local assignment
ID before issue creation. A write-once issue claim takes effect before checkout
or invocation. It remains authoritative after restart and is not released by
failure, stop, or retention expiry. Separate issue numbers are not deduplicated.
A new database is created with mode `0600`; existing permissions are not changed.
Reads use read-only SQLite connections.

## Execution and readback

The task workspace prepares the pinned checkout and invokes the fixed trusted
launcher without the publication credentials in its environment. After confirmed
stop, it checks the result commit's ancestry in a separate private Git repository
and collects bounded output without following symlinks. Publication of the source
ref and Forgejo Generic Package is independent. MCP confirms the exact published
head and packet digest before reporting availability; known receipts can remain
visible when availability changes. Reads never write or repair publication state.

Scheduled maintenance starts from the durable claim and confirmed stop, not a
scan of spool names. The storage adapter checks filesystem identities, private
ownership markers, and mount boundaries before removing selected local copies.
Packet expiry verifies the published bytes against the recorded digest and
receipt and uses the Forgejo file endpoint, not package-version deletion.

Result cursors bind assignment, packet digest, view, position, and expiry. They
last at most 15 minutes and do not survive an MCP server restart.

## Source catalog cursors

The [source catalog](../../../src/honeyforge/components/dispatch/_core/source_catalog.py)
pages up to 50 sources in source-ID order. Its signed cursors bind an offset
to the catalog snapshot and expire 15 minutes from the start of paging, not
15 minutes from the previous page. A restart changes the signing key, so even
an unexpired cursor cannot continue against a new catalog instance.
