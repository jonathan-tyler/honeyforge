"""Check the proof runner's start decisions at the simulated engine boundary."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest
from podman_model import CONTAINERS

FIXTURE = Path(__file__).resolve().parents[1]
POLICY_HOME = "engine's policy"
HARNESS_ENTRIES = {"bin", "calls.jsonl", "oci-calls.jsonl", "probe-readback", POLICY_HOME}
POLICY_OPTIONS = ("--hooks-dir=", "--cdi-spec-dir=", "--runtime=")
OWNED_TEARDOWN_IDS = {
    "container": [digit * 64 for digit in "12345"],
    "network": [digit * 64 for digit in "ab"],
}
UNRELATED_TEARDOWN_IDS = {"container": "6" * 64, "network": "c" * 64}


def run_proof(
    tmp_path: Path, fault: str = "", *, allow_retained_resources: bool = False
) -> tuple[subprocess.CompletedProcess[str], list[list[str]]]:
    commands = tmp_path / "bin"
    policy_home = tmp_path / POLICY_HOME

    commands.mkdir()
    policy_home.mkdir()

    for name in (
        "bash",
        "dirname",
        "jq",
        "podman-compose",
        "mktemp",
        "mkdir",
        "cp",
        "chmod",
        "ln",
        "rm",
        "rmdir",
        "sha256sum",
        "mv",
    ):
        if name == "podman-compose" and fault == "compose:wrong-version":
            shim = commands / name
            _ = shim.write_text(
                "#!/usr/bin/env bash\n"
                '[[ "$*" == "--dry-run --version" ]] || exit 90\n'
                "printf 'podman-compose version 1.5.0\\n'\n"
            )
            shim.chmod(0o755)
            continue

        executable = shutil.which(name)
        assert executable is not None
        (commands / name).symlink_to(executable)

    (commands / "python3").symlink_to(sys.executable)
    _ = shutil.copyfile(Path(__file__).with_name("podman_model.py"), commands / "podman")
    (commands / "podman").chmod(0o755)

    for name in ("readelf", "crun"):
        (commands / name).symlink_to("podman")

    # No inherited shell startup files, provider overrides, or fallback engine path.
    env = {
        "PATH": str(commands),
        "HOME": str(tmp_path),
        "TMPDIR": str(policy_home),
        "PYTHONDONTWRITEBYTECODE": "1",
        "MODEL_DIR": str(tmp_path),
        "MODEL_FAULT": fault,
    }
    assert shutil.which("podman", path=env["PATH"]) == str(commands / "podman")
    assert os.geteuid() != 0, "The proof runner requires a nonroot command workspace"

    result = subprocess.run(
        [str(FIXTURE / "run-proof.sh"), "--run-private-proof"],
        cwd=FIXTURE,
        env=env,
        capture_output=True,
        text=True,
        timeout=25,
        check=False,
    )
    raw_calls = recorded_calls(tmp_path, "calls.jsonl")
    engine_options = {"--remote=false", "--default-mounts-file=/dev/null"}
    trace = [
        [
            arg
            for arg in call
            if arg not in {*engine_options, ""} and not arg.startswith(POLICY_OPTIONS)
        ]
        for call in raw_calls
    ]

    if not allow_retained_resources:
        assert {item.name for item in tmp_path.iterdir()} <= HARNESS_ENTRIES
        assert not any(policy_home.iterdir())

    for raw_call, call in zip(raw_calls, trace, strict=True):
        if call[0] in {"create", "start", "run"} or call[:2] == ["container", "init"]:
            assert engine_options <= set(raw_call)

    return result, trace


def recorded_calls(state: Path, log_name: str) -> list[list[str]]:
    file = state / log_name

    return (
        [cast("list[str]", json.loads(line)) for line in file.read_text().splitlines()]
        if file.exists()
        else []
    )


def start_calls(trace: list[list[str]]) -> list[list[str]]:
    return [call for call in trace if call[0] in {"start", "run"}]


def test_only_initialized_and_inspected_ids_are_started(tmp_path: Path) -> None:
    result, trace = run_proof(tmp_path)

    assert result.returncode == 0, result.stderr
    assert len(start_calls(trace)) == 2

    service_start, probe_start = start_calls(trace)
    probe_id = CONTAINERS["probe"]
    service_ids = set(CONTAINERS.values()) - {probe_id}

    assert service_start[0] == "start"
    assert set(service_start[1:]) == service_ids
    assert probe_start == ["start", "--attach", probe_id]

    # These are Podman argv from the real Compose process, not a Compose fake.
    creates = [call for call in trace if call[0] == "create"]
    assert len(creates) == 5
    assert not any(call[0] in {"pull", "build", "pod", "run"} for call in trace)

    raw_calls = recorded_calls(tmp_path, "calls.jsonl")

    for prefix in POLICY_OPTIONS:
        restrictions = [
            [arg for arg in raw if arg.startswith(prefix)]
            for raw, call in zip(raw_calls, trace, strict=True)
            if call[0] in {"create", "start"} or call[:2] == ["container", "init"]
        ]

        assert len(restrictions[0]) == 1
        assert all(options == restrictions[0] for options in restrictions)

    for call in creates:
        assert {
            "--pull=never",
            "--image-volume=ignore",
            "--http-proxy=false",
            "--read-only-tmpfs=false",
        } <= set(call)
        assert trace.index(call) < trace.index(service_start)

    oci_calls = recorded_calls(tmp_path, "oci-calls.jsonl")

    for container_id, start in [(key, service_start) for key in service_ids] + [
        (probe_id, probe_start)
    ]:
        init = trace.index(["container", "init", container_id])
        inspect = trace.index(["container", "inspect", container_id])
        subject_calls = [call[0] for call in oci_calls if call[1] == container_id]

        assert init < inspect < trace.index(start)
        assert any(call[:2] == ["network", "inspect"] for call in trace[:init])
        assert subject_calls == ["create", "state", "start"]

    assert trace.index(service_start) < trace.index(["container", "inspect", probe_id])
    assert any(
        call[:2] == ["network", "inspect"]
        for call in trace[trace.index(service_start) + 1 : trace.index(probe_start)]
    )


@pytest.mark.parametrize("role", ["gateway", "probe"])
@pytest.mark.parametrize(
    "fault",
    [
        "missing-oci",
        "absent-oci-file",
        "lost-initialization",
        "missing-pid",
        "wrong-runtime",
        "missing-mount",
        "writable-mount",
        "extra-mount",
        "oci-hook",
        "spec-changed-since-init",
        "missing-network",
        "no-endpoint",
        "wrong-network-id",
        "extra-network",
        "projected-networks",
        "wrong-id",
    ],
)
def test_unverified_subject_does_not_start(tmp_path: Path, role: str, fault: str) -> None:
    result, trace = run_proof(tmp_path, f"{role}:{fault}")
    starts = start_calls(trace)

    assert ["container", "inspect", CONTAINERS[role]] in trace, result.stderr
    assert result.returncode != 0

    assert_expected_starts(starts, role)


def assert_expected_starts(starts: list[list[str]], role: str) -> None:
    if role == "gateway":
        assert not starts
    else:
        assert len(starts) == 1
        assert starts[0][0] == "start"
        assert set(starts[0][1:]) == set(CONTAINERS.values()) - {CONTAINERS["probe"]}


@pytest.mark.parametrize("role", ["gateway", "probe"])
@pytest.mark.parametrize("fault", ["tainted-hooks", "tainted-cdi", "nonprivate-after-init"])
def test_changed_policy_or_network_refuses_the_start_call(
    tmp_path: Path, role: str, fault: str
) -> None:
    tainted_policy = fault.startswith("tainted-")
    result, trace = run_proof(tmp_path, f"{role}:{fault}", allow_retained_resources=tainted_policy)

    assert ["container", "inspect", CONTAINERS[role]] in trace, result.stderr
    assert result.returncode != 0
    assert_expected_starts(start_calls(trace), role)

    if tainted_policy:
        assert len(list((tmp_path / POLICY_HOME).glob("*/*/.foreign.json"))) == 1
        assert {item.name for item in tmp_path.iterdir()} <= HARNESS_ENTRIES


@pytest.mark.parametrize("role", ["gateway", "probe"])
@pytest.mark.parametrize(
    "fault",
    [
        "late-reinit",
        "late-state",
        "late-id",
        "late-pid",
        "late-bundle",
        "late-spec",
        "bypass-start",
    ],
)
def test_late_change_cannot_enter_the_oci_workload(tmp_path: Path, role: str, fault: str) -> None:
    result, trace = run_proof(tmp_path, f"{role}:{fault}")
    container_id = CONTAINERS[role]
    oci_calls = recorded_calls(tmp_path, "oci-calls.jsonl")

    assert any(container_id in call[1:] for call in start_calls(trace))
    assert result.returncode != 0
    assert not any(call[:3] == ["container", "inspect", "--format"] for call in trace)

    expected = ["create"] if fault in {"late-reinit", "bypass-start"} else ["create", "state"]

    assert [call[0] for call in oci_calls if call[1] == container_id] == expected


@pytest.mark.parametrize("role", ["gateway", "probe"])
def test_initialization_must_use_the_checked_runtime(tmp_path: Path, role: str) -> None:
    result, trace = run_proof(tmp_path, f"{role}:bypass-init")
    container_id = CONTAINERS[role]

    assert ["container", "init", container_id] in trace, result.stderr
    assert ["container", "inspect", container_id] not in trace
    assert result.returncode != 0
    assert_expected_starts(start_calls(trace), role)


def test_network_must_be_private_before_start(tmp_path: Path) -> None:
    result, trace = run_proof(tmp_path, "network:nonprivate")

    assert any(call[:2] == ["network", "inspect"] for call in trace), result.stderr
    assert result.returncode != 0
    assert not start_calls(trace)


def test_attached_probe_failure_is_not_a_passing_proof(tmp_path: Path) -> None:
    result, trace = run_proof(tmp_path, "probe:exit-nonzero")

    assert ["start", "--attach", CONTAINERS["probe"]] in trace
    assert result.returncode == 23


@pytest.mark.parametrize("fault", ["unfinished", "reported-nonzero", "wrong-terminal-id"])
def test_successful_attach_without_exact_probe_success_is_not_a_passing_proof(
    tmp_path: Path, fault: str
) -> None:
    result, trace = run_proof(tmp_path, f"probe:{fault}")
    probe_id = CONTAINERS["probe"]
    attached = trace.index(["start", "--attach", probe_id])
    read_exit = trace.index(
        [
            "container",
            "inspect",
            "--format",
            "{{.Id}} {{.State.Status}} {{.State.ExitCode}}",
            probe_id,
        ]
    )

    assert attached < read_exit
    assert result.returncode != 0


def test_stopped_probe_with_zero_exit_is_terminal(tmp_path: Path) -> None:
    result, trace = run_proof(tmp_path, "probe:stopped")

    assert ["start", "--attach", CONTAINERS["probe"]] in trace
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("provider", ["compose", "engine", "build", "build-prefix"])
def test_wrong_provider_is_refused_before_preparation(tmp_path: Path, provider: str) -> None:
    result, trace = run_proof(tmp_path, f"{provider}:wrong-version")

    assert result.returncode == 1
    assert trace == ([] if provider == "compose" else [["--version"]])


@pytest.mark.parametrize("role", ["excluded-upstream", "probe"])
def test_dependency_is_refused_before_init(tmp_path: Path, role: str) -> None:
    result, trace = run_proof(tmp_path, f"{role}:dependency")

    assert result.returncode != 0
    assert any(
        call[:2] == ["container", "inspect"] and call[2].endswith(f"_{role}_1") for call in trace
    )
    assert ["container", "init", CONTAINERS[role]] not in trace
    assert len(start_calls(trace)) == (1 if role == "probe" else 0)


def seed_unrelated_resources(state: Path) -> None:
    # Use the same label key with a different value to catch key-only matching too.
    labels = json.dumps({"io.honeyforge.agentgateway.proof": "another-proof-run"})
    container = state / UNRELATED_TEARDOWN_IDS["container"]
    network = state / UNRELATED_TEARDOWN_IDS["network"]

    container.mkdir()
    _ = (container / "labels.json").write_text(labels)
    _ = network.write_text(labels)


def teardown_observation(
    state: Path, trace: list[list[str]], kind: str
) -> tuple[list[str], list[str]]:
    prefix = ["rm", "--force"] if kind == "container" else ["network", "rm"]
    removed = sorted(call[-1] for call in trace if call[:-1] == prefix)
    retained = sorted(
        item.name
        for item in state.iterdir()
        if item.name not in HARNESS_ENTRIES and item.is_dir() == (kind == "container")
    )

    return removed, retained


def assert_exact_teardown(state: Path, trace: list[list[str]], kind: str) -> None:
    assert teardown_observation(state, trace, kind) == (
        OWNED_TEARDOWN_IDS[kind],
        [UNRELATED_TEARDOWN_IDS[kind]],
    ), f"{kind} teardown did not remove exactly the run-owned IDs"


@pytest.mark.parametrize(
    ("fault", "exit_code"),
    [
        ("", 0),
        ("gateway:missing-oci", 1),
        ("probe:missing-oci", 1),
        ("probe:exit-nonzero", 23),
        ("probe:unfinished", 1),
    ],
    ids=["success", "service-guard", "probe-guard", "attach-failure", "probe-not-terminal"],
)
def test_teardown_removes_only_owned_ids(tmp_path: Path, fault: str, exit_code: int) -> None:
    seed_unrelated_resources(tmp_path)

    result, trace = run_proof(tmp_path, fault, allow_retained_resources=True)

    assert result.returncode == exit_code, result.stderr

    for kind in OWNED_TEARDOWN_IDS:
        assert_exact_teardown(tmp_path, trace, kind)


@pytest.mark.parametrize("kind", ["container", "network"])
def test_teardown_oracle_rejects_ineffective_owner_filter(tmp_path: Path, kind: str) -> None:
    seed_unrelated_resources(tmp_path)

    result, trace = run_proof(tmp_path, f"cleanup:{kind}", allow_retained_resources=True)

    # The runner still succeeds: the only fault is loss of ownership discrimination.
    assert result.returncode == 0, result.stderr
    assert teardown_observation(tmp_path, trace, kind) == (
        sorted([*OWNED_TEARDOWN_IDS[kind], UNRELATED_TEARDOWN_IDS[kind]]),
        [],
    )

    with pytest.raises(AssertionError, match=f"{kind} teardown did not remove exactly"):
        assert_exact_teardown(tmp_path, trace, kind)

    other = "network" if kind == "container" else "container"
    assert_exact_teardown(tmp_path, trace, other)
