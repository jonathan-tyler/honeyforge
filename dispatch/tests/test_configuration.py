import json
from pathlib import Path

import httpx
import pytest

from honeyforge_dispatch.composition import create_application

from .forgejo_substitute import ForgejoSubstitute, write_settings


@pytest.mark.parametrize(
    "field,value",
    [
        ("base_url", "https://user:substitute-private-token@forgejo.invalid"),
        ("base_url", "http://untrusted.invalid"),
        ("base_url", "https://forgejo.invalid?token=substitute-private-token"),
        ("dispatch_repository", "owner/../../escape"),
        ("dispatch_label", 0),
        ("worker_override", "untrusted"),
    ],
)
def test_invalid_operator_settings_fail_without_secret_diagnostics(
    tmp_path: Path, field: str, value: object
) -> None:
    substitute = ForgejoSubstitute()
    config = write_settings(tmp_path)
    settings: dict[str, object] = json.loads(config.read_text())
    settings[field] = value
    config.write_text(json.dumps(settings))

    with httpx.Client(transport=httpx.MockTransport(substitute.handle)) as client:
        with pytest.raises(ValueError) as error:
            create_application(config, client)

    assert "substitute-private-token" not in str(error.value)
    assert substitute.requests == []
    assert not (tmp_path / "assignments.sqlite3").exists()
