from pathlib import Path

import pytest

from architecture.check_imports import check


def source(root: Path, module: str, content: str) -> None:
    path = root.joinpath(*module.split(".")).with_suffix(".py")

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


@pytest.mark.parametrize(
    ("consumer", "statement", "error"),
    [
        (
            "honeyforge.mcp.attention",
            "from honeyforge.components.attention_inbox._core.publication import Value",
            "consumer deep import",
        ),
        (
            "honeyforge.http.attention",
            "from honeyforge.components.attention_inbox "
            "import attention_inbox_component_factories as f",
            "restricted component factory",
        ),
        (
            "honeyforge.components.attention_inbox._core.policy",
            "from .._infrastructure import sqlite_store",
            "core-to-infrastructure",
        ),
        (
            "honeyforge.components.attention_inbox._core.policy",
            "from typing import TYPE_CHECKING\n"
            "if TYPE_CHECKING:\n    import starlette as framework",
            "core-to-infrastructure/framework",
        ),
        (
            "honeyforge.components.attention_inbox._core.policy",
            "from .... import composition",
            "component-to-host",
        ),
        (
            "honeyforge.http.attention",
            "import honeyforge.components.attention_inbox._infrastructure.sqlite_store as storage",
            "consumer deep import",
        ),
        (
            "honeyforge.components.attention_inbox._infrastructure.sqlite_store",
            "from ..attention_inbox_component_factories import create",
            "adapter-to-factory",
        ),
        (
            "honeyforge.mcp.attention",
            "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n"
            "    from honeyforge.components.attention_inbox."
            "attention_inbox_component_factories import create as construct",
            "restricted component factory",
        ),
        ("honeyforge.http.attention", "from sqlite3 import connect", "SQLite belongs to"),
        ("honeyforge.mcp.attention", "import sqlite3 as store", "SQLite belongs to"),
        (
            "honeyforge.dispatch.actions",
            "from ..components.dispatch._infrastructure import task_workspace",
            "consumer deep import",
        ),
        (
            "honeyforge.dispatch.mcp_server",
            "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n"
            "    from ..components.dispatch import dispatch_component_factories as factories",
            "restricted component factory",
        ),
        (
            "honeyforge.components.dispatch._core.execution",
            "from .._infrastructure import task_workspace",
            "core-to-infrastructure/framework",
        ),
        (
            "honeyforge.components.dispatch._infrastructure.task_workspace",
            "from ....dispatch import actions",
            "component-to-host",
        ),
        (
            "honeyforge.components.dispatch._core.execution",
            "from honeyforge.components.attention_inbox import AttentionInboxComponent",
            "Dispatch must be independent",
        ),
        *(
            (
                "honeyforge.components.dispatch._core.execution",
                f"import {library}",
                "core-to-infrastructure/framework",
            )
            for library in ("fastmcp", "httpx", "sqlite3", "subprocess")
        ),
    ],
)
def test_forbidden_edges(tmp_path: Path, consumer: str, statement: str, error: str) -> None:
    source(tmp_path, consumer, statement)
    source(
        tmp_path,
        "honeyforge.components.attention_inbox.attention_inbox_component_factories",
        "",
    )
    source(
        tmp_path,
        "honeyforge.components.dispatch.dispatch_component_factories",
        "",
    )

    assert any(error in message for message in check(tmp_path))


def test_public_consumers_declared_construction_and_relative_imports_pass(tmp_path: Path) -> None:
    source(
        tmp_path,
        "honeyforge.http.attention",
        "from honeyforge.components import attention_inbox as inbox",
    )
    source(
        tmp_path,
        "honeyforge.components.attention_inbox.__init__",
        "from ._core.policy import Value",
    )
    source(
        tmp_path,
        "honeyforge.components.attention_inbox._core.policy",
        "from typing import Protocol\nValue = str",
    )
    source(
        tmp_path,
        "honeyforge.composition",
        "from honeyforge.components.attention_inbox."
        "attention_inbox_component_factories import create",
    )
    source(
        tmp_path,
        "honeyforge.components.attention_inbox.attention_inbox_component_factories",
        "",
    )
    source(
        tmp_path, "honeyforge.components.attention_inbox._infrastructure.store", "import sqlite3"
    )

    assert check(tmp_path) == []


def test_type_only_cycle_is_rejected(tmp_path: Path) -> None:
    source(
        tmp_path,
        "honeyforge.components.first.__init__",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n"
        "    from honeyforge.components import second",
    )
    source(
        tmp_path,
        "honeyforge.components.second.__init__",
        "from honeyforge.components import first",
    )

    assert any("import cycle" in message for message in check(tmp_path))


def test_distinct_internal_module_edges_still_form_a_component_cycle(tmp_path: Path) -> None:
    source(
        tmp_path,
        "honeyforge.components.first._core.reader",
        "from honeyforge.components import second",
    )
    source(
        tmp_path,
        "honeyforge.components.second._core.writer",
        "from honeyforge.components import first",
    )
    source(tmp_path, "honeyforge.components.first.__init__", "")
    source(tmp_path, "honeyforge.components.second.__init__", "")

    assert any("import cycle" in message for message in check(tmp_path))


def test_generated_test_output_is_not_repository_source(tmp_path: Path) -> None:
    project = tmp_path / "honeyforge"

    source(project / "output" / "attention-inbox", "venv.dependency", "import importlib")
    source(project / "tests", "test_consumer", "import honeyforge")

    assert check(project / "src", (project / "tests",)) == []


@pytest.mark.parametrize(
    "statement",
    [
        "import importlib",
        "import importlib.util",
        "import importlib.util as loader",
        "from importlib.util import find_spec as find",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import importlib.util",
        "import builtins as runtime",
        "import builtins as runtime\nruntime.__import__('honeyforge')",
        "from builtins import __import__ as load",
    ],
)
def test_dynamic_import_modules_are_rejected(tmp_path: Path, statement: str) -> None:
    source(tmp_path, "honeyforge.mcp.attention", statement)

    assert any("dynamic import mechanisms" in message for message in check(tmp_path))


@pytest.mark.parametrize("function", ["__import__", "eval", "exec"])
def test_dynamic_code_calls_are_rejected(tmp_path: Path, function: str) -> None:
    source(tmp_path, "honeyforge.http.attention", f"{function}('honeyforge')")

    assert any("dynamic code" in message for message in check(tmp_path))
