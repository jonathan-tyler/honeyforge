import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    "module,code,broken_contract",
    [
        (
            "consumer.py",
            "from honeyforge_dispatch.components.dispatch import DispatchComponent\n",
            None,
        ),
        (
            "consumer.py",
            "from .components.dispatch._core import assignment_records\n",
            "Dispatch internals are component-private",
        ),
        (
            "consumer.py",
            "from typing import TYPE_CHECKING\n"
            "if TYPE_CHECKING:\n"
            "    from .components.dispatch.dispatch_component_factories "
            "import ForgejoDispatchSettings\n",
            "Only composition constructs Dispatch",
        ),
        (
            "components/dispatch/_core/import_probe.py",
            "from .._infrastructure import forgejo_assignment_gateway\n",
            "Core has no infrastructure or framework dependencies",
        ),
        (
            "components/dispatch/_core/import_probe.py",
            "import httpx\n",
            "Core has no infrastructure or framework dependencies",
        ),
        (
            "components/dispatch/_core/import_probe.py",
            "import subprocess\n",
            "Core has no infrastructure or framework dependencies",
        ),
        (
            "components/dispatch/_infrastructure/import_probe.py",
            "from honeyforge_dispatch import actions\n",
            "Dispatch cannot depend on its drivers",
        ),
        (
            "actions_probe.py",
            "from .components.dispatch._infrastructure import task_workspace\n",
            "Dispatch internals are component-private",
        ),
    ],
)
def test_import_checker_accepts_public_surface_and_rejects_prohibited_imports(
    tmp_path: Path, module: str, code: str, broken_contract: str | None
) -> None:
    shutil.copytree(PROJECT / "src", tmp_path / "src")
    shutil.copy2(PROJECT / "pyproject.toml", tmp_path / "pyproject.toml")
    (tmp_path / "src" / "honeyforge_dispatch" / module).write_text(code)
    environment = {**os.environ, "PYTHONPATH": str(tmp_path / "src")}

    result = subprocess.run(
        [str(Path(sys.executable).parent / "lint-imports"), "--no-cache"],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    if broken_contract is None:
        assert result.returncode == 0, result.stdout + result.stderr
        assert "4 kept, 0 broken" in result.stdout
    else:
        assert result.returncode != 0
        assert f"{broken_contract} BROKEN" in result.stdout
