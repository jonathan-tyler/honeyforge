# Dispatch development

Dispatch uses the root Python application's development container, lockfile,
and build. Follow the [root environment setup](../attention-inbox/development.md#run-the-ordinary-checks)
and run these focused checks from the repository root inside the container:

```sh
uv sync --locked
.venv/bin/python architecture/check_imports.py
.venv/bin/python -m pytest -q architecture/tests
.venv/bin/python -m pytest -q tests/dispatch
```

The MCP tests use FastMCP with substituted Forgejo endpoints and disposable
SQLite. The Actions tests run the installed command against a loopback Forgejo
substitute, disposable Git repositories, and a deterministic task. Retention
checks advance a controlled clock and observe the actual spool, refs, package
requests, and claim behavior. The synthetic isolation case uses Linux Landlock
ABI 6 or later to check real access through an isolated test launcher. These
checks do not establish live Forgejo or Runner compatibility or validate a
production launcher.

## Verify the regular install

Build from the repository root with `uv build --wheel --out-dir output/dispatch`.
The root wheel contains Assignments, Executions, and the Dispatch commands. The
[root packaging check](../../tests/packaging/verify_installed.py) inspects the
wheel for both components, command metadata, and the MIT license. It also checks
installed Attention Inbox startup independently.

For Dispatch behavior, install the root wheel and locked dependencies, including
pytest and pytest-asyncio, in a disposable Python 3.13 environment outside the
checkout. From the environment's parent directory, run its Python with
`HONEYFORGE_REQUIRE_WHEEL=1` and `-I -m pytest -q /path/to/honeyforge/tests/dispatch`.
Do not install the application in editable mode or add its source to `PYTHONPATH`.

See [Dispatch operations](application.md) for operator settings and
[Dispatch internals](components/dispatch.md) for component ownership.
