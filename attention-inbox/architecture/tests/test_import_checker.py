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
            "attention_inbox.apps.server.driver",
            "from attention_inbox.components.attention_inbox._core.publication import Value",
            "consumer deep import",
        ),
        (
            "attention_inbox.apps.server.driver",
            "from attention_inbox.components.attention_inbox "
            "import attention_inbox_component_factories as f",
            "restricted component factory",
        ),
        (
            "attention_inbox.components.attention_inbox._core.policy",
            "from .._infrastructure import sqlite_store",
            "core-to-infrastructure",
        ),
        (
            "attention_inbox.components.attention_inbox._core.policy",
            "from typing import TYPE_CHECKING\n"
            "if TYPE_CHECKING:\n    import starlette as framework",
            "core-to-infrastructure/framework",
        ),
        (
            "attention_inbox.components.attention_inbox._core.policy",
            "from ....server import composition",
            "component-to-host",
        ),
        (
            "attention_inbox.apps.server.driver",
            "import attention_inbox.components.attention_inbox."
            "_infrastructure.sqlite_store as storage",
            "consumer deep import",
        ),
        (
            "attention_inbox.components.attention_inbox._infrastructure.sqlite_store",
            "from ..attention_inbox_component_factories import create",
            "adapter-to-factory",
        ),
        (
            "attention_inbox.apps.server.driver",
            "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n"
            "    from attention_inbox.components.attention_inbox."
            "attention_inbox_component_factories import create as construct",
            "restricted component factory",
        ),
    ],
)
def test_forbidden_edges(tmp_path: Path, consumer: str, statement: str, error: str) -> None:
    source(tmp_path, consumer, statement)
    source(
        tmp_path,
        "attention_inbox.components.attention_inbox.attention_inbox_component_factories",
        "",
    )

    assert any(error in message for message in check(tmp_path))


def test_public_consumers_declared_construction_and_relative_imports_pass(tmp_path: Path) -> None:
    source(
        tmp_path,
        "attention_inbox.apps.server.driver",
        "from attention_inbox.components import attention_inbox as inbox",
    )
    source(
        tmp_path,
        "attention_inbox.components.attention_inbox.__init__",
        "from ._core.policy import Value",
    )
    source(
        tmp_path,
        "attention_inbox.components.attention_inbox._core.policy",
        "from typing import Protocol\nValue = str",
    )
    source(
        tmp_path,
        "attention_inbox.apps.server.composition",
        "from attention_inbox.components.attention_inbox."
        "attention_inbox_component_factories import create",
    )
    source(
        tmp_path,
        "attention_inbox.components.attention_inbox.attention_inbox_component_factories",
        "",
    )

    assert check(tmp_path) == []


def test_type_only_cycle_is_rejected(tmp_path: Path) -> None:
    source(
        tmp_path,
        "attention_inbox.components.first.__init__",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n"
        "    from attention_inbox.components import second",
    )
    source(
        tmp_path,
        "attention_inbox.components.second.__init__",
        "from attention_inbox.components import first",
    )

    assert any("import cycle" in message for message in check(tmp_path))


def test_distinct_internal_module_edges_still_form_a_component_cycle(tmp_path: Path) -> None:
    source(
        tmp_path,
        "attention_inbox.components.first._core.reader",
        "from attention_inbox.components import second",
    )
    source(
        tmp_path,
        "attention_inbox.components.second._core.writer",
        "from attention_inbox.components import first",
    )
    source(tmp_path, "attention_inbox.components.first.__init__", "")
    source(tmp_path, "attention_inbox.components.second.__init__", "")

    assert any("import cycle" in message for message in check(tmp_path))


def test_generated_test_output_is_not_repository_source(tmp_path: Path) -> None:
    project = tmp_path / "attention-inbox"

    source(tmp_path / "output" / "attention-inbox", "venv.dependency", "import importlib")
    source(project / "tests", "test_consumer", "import attention_inbox")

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
        "import builtins as runtime\nruntime.__import__('attention_inbox')",
        "from builtins import __import__ as load",
    ],
)
def test_dynamic_import_modules_are_rejected(tmp_path: Path, statement: str) -> None:
    source(tmp_path, "attention_inbox.apps.server.driver", statement)

    assert any("dynamic import mechanisms" in message for message in check(tmp_path))


@pytest.mark.parametrize("function", ["__import__", "eval", "exec"])
def test_dynamic_code_calls_are_rejected(tmp_path: Path, function: str) -> None:
    source(tmp_path, "attention_inbox.apps.server.driver", f"{function}('attention_inbox')")

    assert any("dynamic code" in message for message in check(tmp_path))
