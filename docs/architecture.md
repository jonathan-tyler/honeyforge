# honeyforge architecture

honeyforge is a monorepo of independently buildable and releasable projects.
Each project owns its packaging, dependencies, checks, and development
environment. Sharing a repository neither creates a shared runtime nor requires
projects to release together.

- [UI architecture](../ui/docs/architecture.md) covers the optional terminal
  app and its reading components. Its TypeScript and npm rules apply to `ui/`,
  not the entire product.
- [Dispatch operations](../dispatch/docs/application.md) covers MCP submission
  and inspection and the Forgejo Actions entrypoint. The
  [development guide](../dispatch/docs/development.md)
  links to the Python project's checks and component documentation. Dispatch
  does not depend on the UI.
- The [root Python application](attention-inbox/development.md) composes
  Attention Inbox for durable publication over MCP and direct HTTP inspection
  and triage. See [Attention Inbox operations](attention-inbox/operations.md)
  for deployment and client behavior. The terminal preview still uses
  synthetic data and does not depend on the root application.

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

The Actions entrypoint claims an authorized issue before dispatching the original
instructions and a private checkout at a pinned commit to a preconfigured worker.
The worker writes commits in that checkout and a report and supporting files in a
separate packet. Dispatch collects and publishes the outputs independently; the
worker does not need Forgejo access.

An MCP submission is not proof that a worker ran. MCP observes task state and
each publication separately. See [Dispatch operations](../dispatch/docs/application.md)
for the worker isolation prerequisite and interpretation of partial results.
