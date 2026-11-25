# Project context: honeyforge

The honeyforge product provides attention and workspace reading capabilities.
Its optional terminal app currently presents a synthetic attention inbox; neutral
planning observations remain available as a component without a built-in source.
Neither capability defines real publishing, persistence, publisher impact, or
execution policy.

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

The [UI context](ui/CONTEXT.md) collects these reading capabilities.
See [ownership and enforcement](ui/docs/architecture.md) for implementation organization.
