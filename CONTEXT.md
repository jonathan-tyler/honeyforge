# Project context: honeyforge

The honeyforge application provides an attention/workspace interface with a synthetic
attention-inbox preview with session-local triage and group importance, and a read-only planning overview
of an explicitly selected local source. Neither view defines real publishing,
discovery, persistence, publisher impact, or execution policy.

## Language

**honeyforge**:
The product name, always lowercase.

**Attention inbox**:
The collection of observed items available for reading, ordered by group importance,
then oldest receipt first with item identity breaking ties deterministically.

**Item**:
A question, approval, review, action, or notice with stable identity, a group,
description, receipt, and optional source and context. Reading does not action an
item or change group importance; a deliberate focus visit records it as seen.

**Seen**:
Session-local bookkeeping that an item was deliberately visited, not merely rendered
or automatically selected. It does not signal a publisher or grant permission to act.

**Actioned**:
Separate, reversible session-local bookkeeping set explicitly by the reader, not
approval, cancellation, completion, or permission to resume work.

**Group**:
A stable identity attached to items, distinct from its human-facing display label.
Different groups can share a label.

**Group importance**:
A session-local high, medium, or low setting for a group's existing and future items,
defaulting to medium. It changes reading order, not publisher or execution policy.

**Context path**:
An opaque display string accompanying an item, not a filesystem reference to
resolve, open, or execute.

**Planning observation**:
A best-effort initial reading of one selected source, with native recorded statuses
and containment. Its observation time is not record modification time or a promise
of freshness.

**Planning identity**:
A record's identity within its selected source and ancestors; repeated local IDs
under different parents remain distinct.

**Recorded status**:
Source-provided status text, not an inferred completion, liveness, or acceptance
judgment. Missing or empty status is displayed as `Not recorded`.

**Containment**:
The zero-or-one-parent relationship displayed in the planning outline, not a
dependency, priority, or execution order.
