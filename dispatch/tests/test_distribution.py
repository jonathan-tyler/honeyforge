import importlib.metadata
import os
import sys
from pathlib import Path

import honeyforge_dispatch


def test_distribution_has_declared_dependencies_and_installed_entrypoint() -> None:
    distribution = importlib.metadata.distribution("honeyforge-dispatch")
    entrypoints = {entry.name for entry in distribution.entry_points}
    assert "honeyforge-dispatch" in entrypoints
    assert "honeyforge-dispatch-actions" in entrypoints
    assert distribution.requires
    assert honeyforge_dispatch.__file__ is not None

    if os.environ.get("HONEYFORGE_REQUIRE_WHEEL") == "1":
        assert Path(honeyforge_dispatch.__file__).is_relative_to(Path(sys.prefix))
        direct_url = distribution.read_text("direct_url.json")
        assert direct_url is not None
        assert '"editable": true' not in direct_url
        assert ".whl" in direct_url
