# honeyforge

honeyforge is an attention/workspace application with a synthetic attention-inbox
reading preview. The preview does not define real publishing, discovery,
persistence, triage, or group priority policy.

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
