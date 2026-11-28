# Project context: honeyforge

The honeyforge product provides attention and workspace reading capabilities
alongside dispatch. Its optional terminal app presents a synthetic attention
inbox; neutral planning observations have no built-in source. Dispatch accepts
work for a pinned source commit and lets callers inspect task state, returned
commits, and a separate result packet.

See the [product architecture](docs/architecture.md) for project ownership and
execution boundaries.

## Language

**honeyforge**:
The product name, always lowercase.

## Capability contexts

- [Attention inbox](ui/components/attention-inbox/CONTEXT.md) owns item,
  group, importance, and session-local bookkeeping language.
- [Planning overview](ui/components/planning-overview/CONTEXT.md) owns observation,
  recorded status, identity, and containment language.
- [Terminal reading](ui/apps/honeyforge-tui/CONTEXT.md) owns selection and reading
  interaction language.

The [UI context](ui/CONTEXT.md) collects the reading capabilities.
