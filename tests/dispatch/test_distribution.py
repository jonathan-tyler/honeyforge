import json
import os
import sys
from pathlib import Path
from sysconfig import get_path

import pytest

from honeyforge.components import assignments, executions


@pytest.mark.skipif(os.environ.get("HONEYFORGE_REQUIRE_WHEEL") != "1", reason="wheel proof only")
def test_dispatch_components_are_loaded_from_a_regular_honeyforge_wheel_install() -> None:
    site_packages = Path(get_path("purelib")).resolve()
    (metadata,) = site_packages.glob("honeyforge-*.dist-info")
    origin: dict[str, object] = json.loads((metadata / "direct_url.json").read_bytes())

    checkout = Path(__file__).resolve().parents[2]

    assert not Path.cwd().is_relative_to(checkout)
    assert not Path(sys.prefix).is_relative_to(checkout)
    for component in (assignments, executions):
        assert component.__file__ is not None
        assert Path(component.__file__).resolve().is_relative_to(site_packages)

    assert "archive_info" in origin and "dir_info" not in origin
    assert str(origin["url"]).endswith(".whl")
