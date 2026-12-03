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

## Check Compose wiring without an engine

From the Git root, render the shared entry with synthetic settings and no engine
executable. Use the same command with `-f attention-inbox/compose.yaml` in place
of the shared file to compare the standalone entry.

```sh
ATTENTION_PUBLISH_TOKEN=config-publisher ATTENTION_TRIAGE_TOKEN=config-reader \
  ATTENTION_ALLOWED_HOSTS=attention:8080 \
  uvx --from podman-compose==1.5.0 podman-compose --dry-run \
  --podman-path /dev/null --in-pod=false --env-file /dev/null \
  -p inbox-config -f deployment/compose.yaml config
```

Both should show only `attention`, the Inbox build context and `runtime` target,
an internal network without published ports, and `data:/data`. To check the
proof merge, add `--profile proof` and `-f deployment/compose.proof.yaml` after
the shared file and before `config`. Expect the disposable grants, only
`proof-data:/data` on the service, and a test-stage runner on the internal
network. Rendering checks configuration only. Startup, publication, readback,
recreation and teardown require the
[separate shared deployment proof](operations.md#verify-the-shared-deployment-with-disposable-state).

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
