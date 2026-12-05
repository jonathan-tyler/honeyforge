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


def run_proof(
    tmp_path: Path, fault: str = ""
) -> tuple[subprocess.CompletedProcess[str], list[list[str]]]:
    commands = tmp_path / "bin"
    commands.mkdir()

    for name in ("bash", "dirname", "jq", "podman-compose"):
        executable = shutil.which(name)
        assert executable is not None
        (commands / name).symlink_to(executable)

    (commands / "python3").symlink_to(sys.executable)
    _ = shutil.copyfile(Path(__file__).with_name("podman_model.py"), commands / "podman")
    (commands / "podman").chmod(0o755)

    # No inherited shell startup files, provider overrides, or fallback engine path.
    env = {
        "PATH": str(commands),
        "HOME": str(tmp_path),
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
    trace = [
        cast("list[str]", json.loads(line))
        for line in (tmp_path / "calls.jsonl").read_text().splitlines()
    ]

    # Even on refusal, only the fake command directory and trace survive.
    assert sorted(item.name for item in tmp_path.iterdir()) == ["bin", "calls.jsonl"]

    return result, trace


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

    for container_id, start in [(key, service_start) for key in service_ids] + [
        (probe_id, probe_start)
    ]:
        init = trace.index(["container", "init", container_id])
        inspect = trace.index(["container", "inspect", container_id])

        assert init < inspect < trace.index(start)
        assert any(call[:2] == ["network", "inspect"] for call in trace[:init])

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
        "missing-mount",
        "writable-mount",
        "extra-mount",
        "missing-network",
        "no-endpoint",
        "wrong-network-id",
        "extra-network",
        "wrong-id",
    ],
)
def test_unverified_subject_does_not_start(tmp_path: Path, role: str, fault: str) -> None:
    result, trace = run_proof(tmp_path, f"{role}:{fault}")
    starts = start_calls(trace)

    assert ["container", "inspect", CONTAINERS[role]] in trace, result.stderr
    assert result.returncode != 0

    if role == "gateway":
        assert not starts
    else:
        assert len(starts) == 1
        assert starts[0][0] == "start"
        assert set(starts[0][1:]) == set(CONTAINERS.values()) - {CONTAINERS["probe"]}


def test_network_must_be_private_before_start(tmp_path: Path) -> None:
    result, trace = run_proof(tmp_path, "network:nonprivate")

    assert any(call[:2] == ["network", "inspect"] for call in trace), result.stderr
    assert result.returncode != 0
    assert not start_calls(trace)


def test_attached_probe_failure_is_not_a_passing_proof(tmp_path: Path) -> None:
    result, trace = run_proof(tmp_path, "probe:exit-nonzero")

    assert ["start", "--attach", CONTAINERS["probe"]] in trace
    assert result.returncode == 23


def test_successful_attach_without_probe_exit_is_not_a_passing_proof(tmp_path: Path) -> None:
    result, trace = run_proof(tmp_path, "probe:unfinished")
    probe_id = CONTAINERS["probe"]
    attached = trace.index(["start", "--attach", probe_id])
    read_exit = trace.index(
        ["container", "inspect", "--format", "{{.State.Status}} {{.State.ExitCode}}", probe_id]
    )

    assert attached < read_exit
    assert result.returncode != 0
