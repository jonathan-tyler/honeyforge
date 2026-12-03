# Attention Inbox development

The repository-root `honeyforge` Python distribution provides the
`attention-server` command. It does not import Dispatch, the terminal UI, or
any sibling checkout.

## Run the ordinary checks

Open `.devcontainer/attention-inbox/devcontainer.json` from the Git root. This
development environment uses Python 3.13 and bootstraps locked tooling without
installing the application or accessing a container engine. Run from the Git
root inside the container:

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
executable. Use the same command with `-f deployment/attention-inbox/compose.yaml`
in place of the shared file to compare the standalone entry.

```sh
ATTENTION_PUBLISH_TOKEN=config-publisher ATTENTION_TRIAGE_TOKEN=config-reader \
  ATTENTION_ALLOWED_HOSTS=attention:8080 \
  uvx --from podman-compose==1.5.0 podman-compose --dry-run \
  --podman-path /dev/null --in-pod=false --env-file /dev/null \
  -p inbox-config -f deployment/compose.yaml config
```

Both should show only `attention`, the Git root as build context,
`deployment/attention-inbox/Containerfile` at target `runtime`, an internal
network without published ports, and `data:/data`. To render the shared proof,
add `--profile proof` before `-f deployment/compose.yaml` and
`-f deployment/compose.proof.yaml` after it. The service should mount only
`proof-data:/data`; the runner uses target `test` on the same internal network.
For the standalone test, render `deployment/attention-inbox/compose.yaml`
with `--profile test` and `deployment/attention-inbox/compose.test.yaml` as
the second file. The service should instead mount only `fixture:/data`.
Rendering does not prove startup, readback, recreation or teardown. See the
[disposable deployment checks](operations.md#verify-the-shared-deployment-with-disposable-state).

## Application boundaries

`src/honeyforge/composition.py` constructs one component and wires the FastMCP
publication adapter in `honeyforge/mcp/attention.py` and the FastAPI inspection
and triage adapter in `honeyforge/http/attention.py`. The FastAPI lifespan
manages the stateless Streamable HTTP app at exact path `/mcp`. Access checks
apply before either adapter receives a request.

`src/honeyforge/components/attention_inbox/` owns the public component contract,
core policy and storage ports, and private SQLite adapter. Both protocol
adapters use the public component API, not SQLite or component internals. Import
policy runs standalone and during sdist and wheel builds. Only application
composition and designated component tests may import the factory.

See the [Inbox domain context](CONTEXT.md) for terminology and
[Attention Inbox operations](operations.md) for configuration, wire behavior,
backup and image-based checks.
