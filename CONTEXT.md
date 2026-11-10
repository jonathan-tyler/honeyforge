# honeyforge

honeyforge is an attention/workspace application with a synthetic attention-inbox
reading preview and a read-only planning overview of an explicitly selected local
source. Neither view defines publishing, persistence, triage, or execution policy.

## Language

**honeyforge**:
The product name, always lowercase. honey-junction is a naming fallback only,
not a second product or a registered namespace.

**Attention inbox**:
The collection of observed items available for reading, initially ordered oldest
receipt first with item identity breaking ties deterministically.

**Item**:
A question, approval, review, action, or notice with stable identity, a group,
description, receipt, and optional source and context. Reading an item does not
mark it seen, action it, or change its priority.

**Group**:
A stable identity attached to items, distinct from its human-facing display label.
Different groups can share a label.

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
