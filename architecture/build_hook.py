import subprocess
import sys
from typing import Any

from hatchling.builders.config import BuilderConfig
from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class ImportPolicyHook(BuildHookInterface[BuilderConfig]):
    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        # Hatch's build metadata is untyped; enforcement itself has no third-party dependencies.
        subprocess.run([sys.executable, "architecture/check_imports.py"], cwd=self.root, check=True)
