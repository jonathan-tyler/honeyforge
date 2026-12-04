# Dispatch component boundaries

Dispatch has two components in the root wheel:

- [Assignments](../../../src/honeyforge/components/assignments/__init__.py)
  owns the permitted source catalog, fixed work, submission, and the assignment
  view exposed by MCP. It supplies the confirmed frozen input and the issue's
  private binding to a pinned source; edits to the issue body cannot change either.
- [Executions](../../../src/honeyforge/components/executions/__init__.py)
  owns event authorization, the durable attempt claim, workspace preparation,
  and independent source and packet handling. It supplies read-only execution
  observations to Assignments.

The [composition module](../../../src/honeyforge/dispatch/composition.py) selects
both component-owned factories. Each component's core owns policy and ports;
private infrastructure implements them. The root import policy checks private
imports, factory access, dependency direction, and cycles, including type-only
imports, during wheel and source builds. Static checks are not runtime access
control.

## Forgejo operations

The [stdio launcher](../../../src/honeyforge/dispatch/main.py) owns the HTTPX client
for the lifetime of the server. It disables ambient HTTPX environment settings
and transport retries. The private
[submission adapter](../../../src/honeyforge/components/assignments/_infrastructure/forgejo_assignment_gateway.py)
uses that client for commit and issue operations against the configured Forgejo
instance, without following redirects. It makes no retry after an uncertain
write: a lost response does not establish that Forgejo made no change. The
adapter also writes and compares byte-bounded input packages at the same origin.

## SQLite records

Both components use the existing operator-configured SQLite database, but
each adapter accesses only its own tables. Assignments stores the original
source, commit, and instructions under a local assignment ID before issue
creation. Executions claims the issue and assignment before checkout or
invocation. The claim remains authoritative after restart and is not released
by failure, stop, or retention expiry. Separate issue numbers are not
deduplicated.

A new database is created with mode `0600`; existing permissions are not
changed. Reads use read-only SQLite connections. No record migration is
required for this layout.

## Execution and readback

The supervisor stages the workspace and pinned checkout after validating the
frozen execution choice. Its Host/VM adapter invokes the fixed trusted launcher.
Its local Dev Container adapter restricts entry to the owned Podman container
and maps only the attempt checkout, instructions, packet and home. Neither
adapter receives publication credentials. Only an eligible result with confirmed
stop permits the supervisor to check result ancestry in a separate private Git
repository and collect bounded packets without following symlinks.
Publication of the source ref and
Forgejo Generic Package is independent. MCP confirms the exact published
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

The [source catalog](../../../src/honeyforge/components/assignments/_core/source_catalog.py)
pages up to 50 sources in source-ID order. Its signed cursors bind an offset
to the catalog snapshot and expire 15 minutes from the start of paging, not
15 minutes from the previous page. A restart changes the signing key, so even
an unexpired cursor cannot continue against a new catalog instance.
