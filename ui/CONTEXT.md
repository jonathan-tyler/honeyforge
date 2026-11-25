# UI reading context

The honeyforge UI presents synthetic attention inbox observations and retains
neutral planning reading capabilities without a built-in source.

## Capability contexts

- [Attention inbox](components/attention-inbox/CONTEXT.md) owns item, group,
  importance, and session-local bookkeeping language.
- [Planning overview](components/planning-overview/CONTEXT.md) owns observation,
  recorded status, identity, and containment language.
- [Terminal reading](apps/honeyforge-tui/CONTEXT.md) owns selection and reading
  interaction language.

See [ownership and enforcement](docs/architecture.md) for UI organization.
