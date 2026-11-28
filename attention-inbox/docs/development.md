# Attention Inbox development

The `attention-inbox/` project owns the `attention-inbox` Python distribution
and its `attention-server` command. It does not import Dispatch, the terminal
UI, or any sibling checkout.

## Run the ordinary checks

Open `attention-inbox/.devcontainer/devcontainer.json` from the Git root. This
development environment uses Python 3.13 and bootstraps locked tooling without
installing the application or accessing a container engine. Run from
`attention-inbox/` inside the container:

```sh
uv sync --locked
.venv/bin/ruff format --check .
.venv/bin/ruff check .
.venv/bin/pyright
.venv/bin/python architecture/check_imports.py
.venv/bin/python -m pytest -q
.venv/bin/python tests/packaging/verify_installed.py
```

The packaging check builds the sdist and wheel, checks their contents, and
installs the wheel and locked runtime dependencies noneditably outside the
checkout. It tests installed CLI startup rejection and exercises the installed
composition over loopback using the real MCP and HTTP clients with disposable
grants. Packaging artifacts go under `output/attention-inbox/packaging/` at the
Git root. This does not verify an image, engine networking, or named volumes.

## Application boundaries

`src/attention_inbox/apps/server/composition.py` constructs one component and
wires the standalone FastMCP publication driver in `inbox_mcp.py` and direct
FastAPI inspection and triage in `inbox_controller.py`. The FastAPI lifespan
manages the stateless Streamable HTTP app at exact path `/mcp`. Access checks
apply before either driver receives a request.

`components/attention_inbox/` owns the public component contract, core policy
and ports, and private SQLite adapter. Import policy runs both standalone and
during sdist and wheel builds. Only server composition and designated
component tests may import the component factory.

For configuration, wire behavior, backup and image-based checks, see
[Attention Inbox operations](operations.md).
