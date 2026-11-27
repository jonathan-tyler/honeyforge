# honeyforge architecture

honeyforge is a monorepo of independently buildable and releasable projects.
Each project owns its packaging, dependencies, checks, and development
environment. Sharing a repository neither creates a shared runtime nor requires
projects to release together.

- [UI architecture](../ui/docs/architecture.md) covers the optional terminal
  app and its reading components. Its TypeScript and npm rules apply to `ui/`,
  not the entire product.
- [Dispatch operations](../dispatch/docs/application.md) covers submission and
  inspection over MCP. The [development guide](../dispatch/docs/development.md)
  links to the Python project's checks and component documentation. Dispatch
  does not depend on the UI.

## Package by component

Within a project, organize code around cohesive capabilities. A component
offers a narrow public surface for its operations and data contracts. Its core
owns policy and defines the interfaces it needs from the outside; its private
infrastructure implements those interfaces. The application explicitly composes
the selected adapters and components at startup. Drivers use the public
component surface, not its internals. Each project owns the enforcement suited
to its language and packaging.

## Intended execution handoff

The execution design starts with a durable ingress packet containing the work
instructions and one private repository checkout at a pinned commit in a
preconfigured environment. The agent can work from the packet and checkout
without access to the planning session or its conversation.

The intended outputs are commits against that same repository and a separate
durable result packet. Execution-side preparation and collection handle the
transfers into and out of the environment, so the agent need not operate
Forgejo directly.

Current Dispatch only records and requests work and lets callers inspect
intake. The execution handoff described here is intended, not implemented by
this service: a confirmed dispatch request is not evidence that an environment
was prepared, a worker ran, or any output was collected.
