# Attention inbox client

The attention inbox client provides synthetic item observations and session-local
triage. Reading order and markers do not change publisher or execution policy.

## Language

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
