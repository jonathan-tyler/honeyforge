# honeyforge architecture

honeyforge has a root Python application and an independently packaged
terminal UI. The root wheel installs Attention Inbox and the Assignments and
Executions components that serve Dispatch. Attention Inbox and Dispatch have
separate entry points and settings and do not need one another's services.

- [UI architecture](../ui/docs/architecture.md) covers the optional terminal
  app and its reading components. Its TypeScript and npm rules apply to `ui/`,
  not the entire product.
- [Dispatch operations](dispatch/application.md) covers MCP submission and
  inspection and the Forgejo Actions entrypoint. See the
  [Dispatch development guide](dispatch/development.md) for its focused checks.
- [Attention Inbox](attention-inbox/operations.md) provides durable MCP
  publication and direct HTTP inspection and triage. See
  [Attention Inbox development](attention-inbox/development.md) for its checks.
  The terminal preview uses synthetic data and does not depend on the Python
  application.

The [shared Compose entry](../deployment/compose.yaml) deploys only Attention
Inbox, using the same root application build as the
[standalone Inbox entry](../deployment/attention-inbox/compose.yaml). The two
entries have separate project state; neither depends on Dispatch or the UI.

## Package by component

Within a project, organize code around cohesive capabilities. A component
offers a narrow public surface for its operations and data contracts. Its core
owns policy and defines the interfaces it needs from the outside; its private
infrastructure implements those interfaces. The application explicitly composes
the selected adapters and components at startup. Drivers use the public
component surface, not its internals. Each project owns the enforcement suited
to its language and packaging.

## Execution handoff

Assignments resolves the original instructions and pinned source for an issue.
Executions claims an authorized attempt before preparing a private checkout at
that commit and transferring the instructions to the preconfigured worker.
The worker writes commits in that checkout and a report and supporting files in a
separate packet. Executions collects and publishes the outputs independently; the
worker does not need Forgejo access.

An MCP submission is not proof that a worker ran. MCP observes task state and
each publication separately. See [Dispatch operations](dispatch/application.md)
for the worker isolation prerequisite and interpretation of partial results.
