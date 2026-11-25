# Planning overview

The planning overview describes read-only observations with source-native statuses
and containment. It does not infer execution policy or define a source format.

## Language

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
