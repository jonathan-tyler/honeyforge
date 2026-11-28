"""Synthetic identity and preflight failures; never contact a backing engine."""

import json
import os
import socket
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from runtime import engine
from runtime.engine import validate_identity

SOURCE = "/run/user/1000/podman/podman.sock"


def identity(**changes: object) -> dict[str, object]:
    return {
        "host": {
            "security": {"rootless": True},
            "remoteSocket": {"path": SOURCE},
            "idMappings": {"uidmap": [{"container_id": 0, "host_id": 1000, "size": 1}]},
        }
        | changes
    }


@pytest.mark.parametrize(
    ("change", "condition", "observation"),
    [
        ({"security": {"rootless": False}}, "host.security.rootless", "false"),
        (
            {"remoteSocket": {"path": "/run/podman/podman.sock"}},
            "host.remoteSocket.path",
            "/run/podman/podman.sock",
        ),
        ({"idMappings": {"uidmap": {}}}, "host.idMappings.uidmap", "dict"),
        ({"security": None}, "host.security", "null"),
        ({"security": {"rootless": "sensitive-unrelated-data"}}, "host.security.rootless", "str"),
        ({"security": {"rootless": 1}}, "host.security.rootless", "observed=1"),
        ({"remoteSocket": {"path": SOURCE + "/../podman.sock"}}, "host.remoteSocket.path", "../"),
        ({"idMappings": {"uidmap": []}}, "host.idMappings.uidmap.owner", "missing"),
        (
            {"idMappings": {"uidmap": [{"container_id": 0, "host_id": 1001, "size": 1}]}},
            "host.idMappings.uidmap.owner",
            "1001",
        ),
    ],
)
def test_identity_failure_names_condition_and_safe_observation(
    change: dict[str, object], condition: str, observation: str
) -> None:
    with pytest.raises(ValueError) as failure:
        validate_identity(identity(**change), 1000, SOURCE)

    message = str(failure.value)

    assert condition in message
    assert "expected=" in message
    assert "observed=" in message
    assert observation in message
    assert "sensitive-unrelated-data" not in message


@pytest.mark.parametrize(
    "entries",
    [
        [{"container_id": False, "host_id": 1000, "size": True}],
        [{"container_id": 0, "host_id": "1000", "size": 1}],
        [{"container_id": 0, "host_id": 1000, "size": 0}],
        [{"container_id": -1, "host_id": 1000, "size": 1}],
        [{"container_id": 0, "host_id": 1000.0, "size": 1}],
        [{"container_id": 0, "host_id": 1000}],
        [None, {"container_id": 0, "host_id": 1000, "size": 1}],
        [{"container_id": 0, "host_id": 1000, "size": 1}, None],
        [{"container_id": 0, "host_id": 1000, "size": 1}] * 2,
        [
            {"container_id": 0, "host_id": 1000, "size": 1},
            {"container_id": 0, "host_id": 1001, "size": 1},
        ],
        [
            {"container_id": 0, "host_id": 1000, "size": 1},
            {"container_id": 1, "host_id": 999, "size": 2},
        ],
    ],
)
def test_identity_rejects_malformed_or_ambiguous_mappings(entries: list[object]) -> None:
    with pytest.raises(ValueError, match="host.idMappings.uidmap"):
        validate_identity(identity(idMappings={"uidmap": entries}), 1000, SOURCE)


@pytest.mark.parametrize("reported_source", [SOURCE, "unix:///run/user/1000/podman/podman.sock"])
def test_identity_accepts_owner_with_disjoint_subordinate_ranges(reported_source: str) -> None:
    entries = [
        {"container_id": 1, "host_id": 100000, "size": 65536},
        {"container_id": 0, "host_id": 1000, "size": 1},
    ]

    result = validate_identity(
        identity(remoteSocket={"path": reported_source}, idMappings={"uidmap": entries}),
        1000,
        SOURCE,
    )

    assert result == {"uid": 1000, "source": SOURCE, "rootless": True, "uidmap": entries}


@pytest.mark.parametrize(
    "reported_source",
    [
        None,
        True,
        1000,
        {},
        [],
        "",
        "relative.sock",
        "unix:",
        "unix://",
        "unix:///",
        "unix:/run/user/1000/podman/podman.sock",
        "unix://run/user/1000/podman/podman.sock",
        "unix://localhost/run/user/1000/podman/podman.sock",
        "unix://user:secret@host/run/user/1000/podman/podman.sock",
        "tcp:///run/user/1000/podman/podman.sock",
        "UNIX:///run/user/1000/podman/podman.sock",
        "unix:////run/user/1000/podman/podman.sock",
        "//run/user/1000/podman/podman.sock",
        "unix:///run/user/1001/podman/podman.sock",
        "/run/user/1001/podman/podman.sock",
        "unix:///var/run/user/1000/podman/podman.sock",
        "unix:///run/user/1000/podman/../podman/podman.sock",
        "unix:///run/user/1000/podman/./podman.sock",
        "unix:///run/user/1000/podman//podman.sock",
        "unix:///run/user/1000/podman/podman%2Esock",
        "unix://%2Frun%2Fuser%2F1000%2Fpodman%2Fpodman.sock",
        "unix:///run/user/1000/podman/podman.sock?",
        "unix:///run/user/1000/podman/podman.sock#",
        "unix:///run/user/1000/podman/podman.sock?path=/another.sock",
        "unix:///run/user/1000/podman/podman.sock#fragment",
        " unix:///run/user/1000/podman/podman.sock",
        "unix:///run/user/1000/podman/podman.sock\n",
        "unix:///run/user/1000/podman/podman.sock\x00",
        "unix:///run/user/1000/podman/podman.sock/",
    ],
)
def test_identity_rejects_other_socket_address_interpretations(reported_source: object) -> None:
    with pytest.raises(ValueError) as failure:
        validate_identity(identity(remoteSocket={"path": reported_source}), 1000, SOURCE)

    message = str(failure.value)

    assert "host.remoteSocket.path" in message
    assert f'expected="{SOURCE}"' in message
    assert "observed=" in message


@pytest.mark.parametrize(
    "reported_source",
    [
        "unix://user:private-token@host" + SOURCE,
        "unix://localhost" + SOURCE + "?token=private-token",
        "unix://" + SOURCE + "#private-token",
    ],
)
def test_socket_diagnostics_redact_authority_query_and_fragment(reported_source: str) -> None:
    with pytest.raises(ValueError) as failure:
        validate_identity(identity(remoteSocket={"path": reported_source}), 1000, SOURCE)

    message = str(failure.value)

    assert "host.remoteSocket.path" in message
    assert SOURCE in message
    assert "value redacted" in message
    assert "private-token" not in message


@pytest.mark.parametrize("source", ["/run/engine[1].sock", '/run/engine".sock', "/run/café.sock"])
def test_uri_requires_literal_uri_path_characters_without_encoding(source: str) -> None:
    assert (
        validate_identity(identity(remoteSocket={"path": source}), 1000, source)["source"] == source
    )

    with pytest.raises(ValueError, match="host.remoteSocket.path"):
        validate_identity(identity(remoteSocket={"path": "unix://" + source}), 1000, source)


@pytest.mark.parametrize("prefix", ["", "unix://"])
def test_socket_source_can_use_other_literal_uri_path_characters(prefix: str) -> None:
    source = "/custom/AZaz09-._~!$&'()*+,;=:@.sock"

    result = validate_identity(identity(remoteSocket={"path": prefix + source}), 1000, source)

    assert result["source"] == source


@pytest.mark.parametrize("info", [None, [], {}, {"host": None}])
def test_identity_rejects_absent_or_malformed_host(info: object) -> None:
    with pytest.raises(ValueError, match="expected=object"):
        validate_identity(info, 1000, SOURCE)


@pytest.mark.parametrize("uid", [0, -1, True])
def test_identity_requires_positive_integer_owner(uid: int) -> None:
    with pytest.raises(ValueError, match="declared_uid"):
        validate_identity(identity(), uid, SOURCE)


@pytest.mark.parametrize(
    "source",
    [
        "",
        "relative.sock",
        "unix:///run/user/1000/podman/podman.sock",
        "//run/user/1000/podman/podman.sock",
        SOURCE + "/",
        SOURCE + "//extra",
        SOURCE + "/.",
        SOURCE + "/../podman.sock",
        SOURCE + "?query",
        SOURCE + "#fragment",
        "/run/user/1000/podman/podman%2Esock",
        SOURCE + "\\extra",
        SOURCE + "\x01",
        SOURCE + "\n",
        SOURCE + "\t",
        SOURCE + " ",
        SOURCE + "\x7f",
    ],
)
def test_declared_source_must_be_an_unambiguous_literal_path(
    source: str, mounted_socket: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(ValueError, match="declared_socket_source"):
        validate_identity(identity(remoteSocket={"path": source}), 1000, source)

    monkeypatch.setenv("ATTENTION_ENGINE_SOCKET_SOURCE", source)

    with pytest.raises(ValueError, match="declared_socket_source"):
        engine.preflight()


@pytest.fixture
def mounted_socket(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    path = tmp_path / "engine.sock"

    def no_engine(*args: object, **kwargs: object) -> str:
        pytest.fail("Synthetic preflight must not contact an engine")

    monkeypatch.setattr(subprocess, "check_output", no_engine)

    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(path))
        monkeypatch.setattr(engine, "SOCKET", path)
        monkeypatch.setenv("ATTENTION_ENGINE_UID", str(os.geteuid()))
        monkeypatch.setenv("ATTENTION_ENGINE_SOCKET_SOURCE", SOURCE)

        yield path


@pytest.mark.parametrize(
    ("name", "value", "condition"),
    [
        ("ATTENTION_ENGINE_UID", None, "ATTENTION_ENGINE_UID"),
        ("ATTENTION_ENGINE_UID", "not-an-id-secret", "ATTENTION_ENGINE_UID"),
        ("ATTENTION_ENGINE_UID", "0", "declared_uid"),
        ("ATTENTION_ENGINE_UID", "999999", "runner_uid"),
        ("ATTENTION_ENGINE_SOCKET_SOURCE", None, "ATTENTION_ENGINE_SOCKET_SOURCE"),
        ("ATTENTION_ENGINE_SOCKET_SOURCE", "relative.sock", "declared_socket_source"),
    ],
)
def test_preflight_rejects_configuration_before_contacting_engine(
    mounted_socket: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    value: str | None,
    condition: str,
) -> None:
    if value is None:
        monkeypatch.delenv(name)
    else:
        monkeypatch.setenv(name, value)

    with pytest.raises(ValueError) as failure:
        engine.preflight()

    assert condition in str(failure.value)
    assert "not-an-id-secret" not in str(failure.value)


@pytest.mark.parametrize("reported_source", [SOURCE, "unix:///run/user/1000/podman/podman.sock"])
def test_preflight_validates_version_and_identity_with_synthetic_responses(
    mounted_socket: Path, monkeypatch: pytest.MonkeyPatch, reported_source: str
) -> None:
    def reply(command: list[str], **kwargs: object) -> str:
        assert command[:3] == engine.COMMAND

        if command[3:] == ["version", "--format=json"]:
            return json.dumps({"Client": {"Version": "5.6.2"}, "Server": {"Version": "5.6.1"}})

        assert command[3:] == ["info", "--format=json"]

        return json.dumps(
            identity(
                remoteSocket={"path": reported_source},
                idMappings={"uidmap": [{"container_id": 0, "host_id": os.geteuid(), "size": 1}]},
            )
        )

    monkeypatch.setattr(subprocess, "check_output", reply)

    result = engine.preflight()

    assert result["uid"] == os.geteuid()
    assert result["source"] == SOURCE
    assert result["rootless"] is True


@pytest.mark.parametrize(
    ("change", "condition"),
    [
        ({"security": None}, "host.security"),
        ({"security": {"rootless": False}}, "host.security.rootless"),
        ({"security": {"rootless": 1}}, "host.security.rootless"),
        ({"remoteSocket": {}}, "host.remoteSocket.path"),
        ({"remoteSocket": {"path": SOURCE + "/../podman.sock"}}, "host.remoteSocket.path"),
        (
            {"remoteSocket": {"path": "unix://localhost" + SOURCE}},
            "host.remoteSocket.path",
        ),
        (
            {"remoteSocket": {"path": "unix:///run/user/1000/podman/podman%2Esock"}},
            "host.remoteSocket.path",
        ),
        ({"idMappings": None}, "host.idMappings"),
        ({"idMappings": {"uidmap": {}}}, "host.idMappings.uidmap"),
        ({"idMappings": {"uidmap": []}}, "host.idMappings.uidmap.owner"),
        (
            {
                "idMappings": {
                    "uidmap": [{"container_id": 0, "host_id": os.geteuid() + 1, "size": 1}]
                }
            },
            "host.idMappings.uidmap.owner",
        ),
        (
            {
                "idMappings": {
                    "uidmap": [{"container_id": False, "host_id": os.geteuid(), "size": True}]
                }
            },
            "host.idMappings.uidmap[0].container_id",
        ),
        (
            {
                "idMappings": {
                    "uidmap": [{"container_id": 0, "host_id": os.geteuid(), "size": 1}, None]
                }
            },
            "host.idMappings.uidmap[1]",
        ),
        (
            {
                "idMappings": {
                    "uidmap": [{"container_id": 0, "host_id": os.geteuid(), "size": 1}] * 2
                }
            },
            "host.idMappings.uidmap[1].container_id",
        ),
    ],
)
def test_preflight_rejects_untrusted_engine_identity_at_startup_gate(
    mounted_socket: Path,
    monkeypatch: pytest.MonkeyPatch,
    change: dict[str, object],
    condition: str,
) -> None:
    info = identity(**({"remoteSocket": {"path": "unix://" + SOURCE}} | change))

    def reply(command: list[str], **kwargs: object) -> str:
        assert command[:3] == engine.COMMAND

        if command[3:] == ["version", "--format=json"]:
            return '{"Client": {"Version": "5.6.2"}, "Server": {"Version": "5.6.1"}}'

        assert command[3:] == ["info", "--format=json"]

        return json.dumps(info | {"unrelated": "private-engine-data"})

    monkeypatch.setattr(subprocess, "check_output", reply)

    with pytest.raises(ValueError) as failure:
        engine.preflight()

    message = str(failure.value)

    assert condition in message
    assert "expected=" in message
    assert "observed=" in message
    assert "private-engine-data" not in message


@pytest.mark.parametrize("case", ["missing", "regular-file", "wrong-owner", "inaccessible"])
def test_preflight_distinguishes_socket_failures_without_engine_contact(
    mounted_socket: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    if case in ("missing", "regular-file"):
        mounted_socket.unlink()

        if case == "regular-file":
            mounted_socket.touch()

        condition = "mounted_socket.stat" if case == "missing" else "mounted_socket.type"
    elif case == "wrong-owner":
        metadata = mounted_socket.stat()
        wrong_owner = os.stat_result(
            (
                metadata.st_mode,
                metadata.st_ino,
                metadata.st_dev,
                metadata.st_nlink,
                os.geteuid() + 1,
                metadata.st_gid,
                metadata.st_size,
                0,
                0,
                0,
            )
        )

        def wrong_stat(self: Path) -> os.stat_result:
            return wrong_owner

        monkeypatch.setattr(Path, "stat", wrong_stat)
        condition = "mounted_socket.owner_uid"
    else:

        def denied_access(*args: object) -> bool:
            return False

        monkeypatch.setattr(os, "access", denied_access)
        condition = "mounted_socket.access"

    with pytest.raises(ValueError, match=condition):
        engine.preflight()


@pytest.mark.parametrize(
    ("response", "condition", "observation"),
    [
        ("not-json-sensitive", "version.json", "valid JSON"),
        ("[]", "version", "list"),
        ('{"Client": null}', "version.Client", "null"),
        ('{"Client": {"Version": "4.9.0"}}', "version.Client.Version", "observed=4"),
        (
            '{"Client": {"Version": "5.6.2"}, "Server": {"Version": "4.9.0"}}',
            "version.Server.Version",
            "observed=4",
        ),
    ],
)
def test_preflight_reports_bad_version_metadata_without_dumping_output(
    mounted_socket: Path,
    monkeypatch: pytest.MonkeyPatch,
    response: str,
    condition: str,
    observation: str,
) -> None:
    def reply(*args: object, **kwargs: object) -> str:
        return response

    monkeypatch.setattr(subprocess, "check_output", reply)

    with pytest.raises(ValueError) as failure:
        engine.preflight()

    assert condition in str(failure.value)
    assert observation in str(failure.value)
    assert "not-json-sensitive" not in str(failure.value)


@pytest.mark.parametrize("operation", ["version", "info"])
@pytest.mark.parametrize("case", ["exit", "timeout", "missing-client", "bad-json", "encoding"])
def test_preflight_reports_command_failures_without_raw_output(
    mounted_socket: Path, monkeypatch: pytest.MonkeyPatch, operation: str, case: str
) -> None:
    def reply(command: list[str], **kwargs: object) -> str:
        if command[3] != operation:
            return '{"Client": {"Version": "5.6.2"}, "Server": {"Version": "5.6.1"}}'

        if case == "exit":
            raise subprocess.CalledProcessError(125, command, "sensitive-output", "sensitive-error")

        if case == "timeout":
            raise subprocess.TimeoutExpired(command, 30, "sensitive-output", "sensitive-error")

        if case == "missing-client":
            raise FileNotFoundError(2, "sensitive-error")

        if case == "encoding":
            raise UnicodeDecodeError("utf-8", b"sensitive-output\xff", 16, 17, "invalid byte")

        return "sensitive-output"

    monkeypatch.setattr(subprocess, "check_output", reply)

    with pytest.raises(ValueError) as failure:
        engine.preflight()

    assert operation in str(failure.value)
    assert "sensitive" not in str(failure.value)
    assert failure.value.__suppress_context__


def test_identity_path_diagnostic_is_bounded_escaped_and_excludes_unrelated_metadata() -> None:
    info = identity(remoteSocket={"path": "/wrong\n" + "x" * 300, "unrelated": "private-value"})

    with pytest.raises(ValueError) as failure:
        validate_identity(info, 1000, SOURCE)

    message = str(failure.value)

    assert SOURCE in message
    assert "\\n" in message
    assert "\n" not in message
    assert "truncated" in message
    assert "x" * 257 not in message
    assert "private-value" not in message
