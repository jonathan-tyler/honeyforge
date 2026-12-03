"""Build an sdist/wheel and verify a regular install outside the source tree."""

import json
import os
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from configparser import ConfigParser
from pathlib import Path

import httpx


def run(*command: str, cwd: Path) -> None:
    subprocess.run(command, cwd=cwd, check=True, timeout=120)


def network_probe(root: Path, isolated: Path, interpreter: str) -> None:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    url = f"http://127.0.0.1:{port}"
    environment = os.environ | {
        "ATTENTION_DB_PATH": str(isolated / "network.sqlite"),
        "ATTENTION_PUBLISH_TOKEN": "disposable-publisher",
        "ATTENTION_TRIAGE_TOKEN": "disposable-reader",
        "ATTENTION_ALLOWED_HOSTS": f"127.0.0.1:{port}",
    }

    with (isolated / "service.log").open("w+") as log:
        process = subprocess.Popen(
            [interpreter, "-I", str(root / "tests/packaging/serve_installed.py"), str(port)],
            cwd=isolated,
            env=environment,
            stdout=log,
            stderr=log,
        )

        try:
            for _ in range(100):
                if process.poll() is not None:
                    raise RuntimeError("Installed service exited before readiness")

                try:
                    response = httpx.get(
                        url + "/api/v1/snapshot",
                        headers={"Authorization": "Bearer disposable-reader"},
                        timeout=1,
                    )

                    if response.status_code == 200:
                        break
                except httpx.TransportError:
                    pass

                time.sleep(0.1)
            else:
                raise RuntimeError("Installed service did not become ready")

            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-q",
                    "deployment/attention-inbox/runtime/network_tests.py",
                ],
                cwd=root,
                env=os.environ | {"ATTENTION_TEST_URL": url, "ATTENTION_TEST_STORAGE_FAILURE": "0"},
                check=True,
                timeout=120,
            )
        finally:
            process.terminate()

            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)

        log.seek(0)
        output = log.read()

        assert not any(
            value in output for value in ["disposable-publisher", "disposable-reader", "Synthetic"]
        )


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    output = root / "output/attention-inbox/packaging"

    output.mkdir(parents=True, exist_ok=True)

    work = Path(tempfile.mkdtemp(prefix="installed-", dir=output))

    run("uv", "build", "--out-dir", str(work), cwd=root)

    wheels = list(work.glob("*.whl"))

    assert len(wheels) == 1

    with tarfile.open(next(work.glob("*.tar.gz"))) as archive:
        allowed_roots = {
            ".gitignore",
            ".containerignore",
            "src",
            "architecture",
            "tests",
            "deployment",
            "docs",
            "CONTEXT.md",
            "LICENSE.md",
            "pyproject.toml",
            "uv.lock",
            "PKG-INFO",
        }

        assert all(Path(name).parts[1] in allowed_roots for name in archive.getnames())
        assert not any(
            {"attention_inbox", "attention_index"}.intersection(Path(name).parts[1:2])
            for name in archive.getnames()
        )

    with zipfile.ZipFile(wheels[0]) as archive:
        names = archive.namelist()

        assert {
            "honeyforge/main.py",
            "honeyforge/composition.py",
            "honeyforge/http/attention.py",
            "honeyforge/mcp/attention.py",
            "honeyforge/components/attention_inbox/attention_inbox_component.py",
        } <= set(names)
        assert not any(name.startswith(("attention_inbox/", "attention_index/")) for name in names)

        metadata = [name for name in names if name.endswith(".dist-info/METADATA")]

        assert len(metadata) == 1
        package_metadata = archive.read(metadata[0])
        assert b"\nName: honeyforge\n" in package_metadata
        assert b"\nRequires-Dist: httpx" in package_metadata
        assert b"\nLicense-Expression: MIT\n" in package_metadata
        info = metadata[0].removesuffix("/METADATA")
        assert archive.read(f"{info}/licenses/LICENSE.md") == (root / "LICENSE.md").read_bytes()
        assert not any(name.endswith(".dist-info/licenses/NOTICE.md") for name in names)
        assert not any(name.startswith("agent_services/") for name in names)
        assert not any("/tests/" in name or name.startswith("architecture/") for name in names)

        entrypoints = ConfigParser()
        entrypoints.read_string(archive.read(f"{info}/entry_points.txt").decode("utf-8"))

        dispatch_drivers = {
            "honeyforge-dispatch": "honeyforge.dispatch.main:main",
            "honeyforge-dispatch-actions": "honeyforge.dispatch.actions:main",
            "honeyforge-dispatch-retention": "honeyforge.dispatch.maintenance:main",
        }

        assert dispatch_drivers.items() <= entrypoints["console_scripts"].items()
        assert {
            "honeyforge/components/assignments/__init__.py",
            "honeyforge/components/assignments/_core/assignments_component_application.py",
            "honeyforge/components/assignments/_infrastructure/sqlite_assignment_records.py",
            "honeyforge/components/executions/__init__.py",
            "honeyforge/components/executions/_core/executions_component_application.py",
            "honeyforge/components/executions/_infrastructure/sqlite_attempt_records.py",
        } <= set(names)
        assert not any(
            name.startswith(("honeyforge_dispatch/", "honeyforge/components/dispatch/"))
            for name in names
        )

    requirements = work / "requirements.txt"
    run(
        "uv",
        "export",
        "--quiet",
        "--locked",
        "--no-dev",
        "--no-emit-project",
        "--output-file",
        str(requirements),
        cwd=root,
    )

    # Keep the interpreter, working directory and synthetic database outside the checkout.
    with tempfile.TemporaryDirectory(prefix="attention-inbox-installed-") as temporary:
        isolated = Path(temporary)
        venv = isolated / "venv"

        run("uv", "venv", "--python", "3.13", str(venv), cwd=isolated)
        interpreter = str(venv / "bin" / "python")

        run(
            "uv",
            "pip",
            "install",
            "--python",
            interpreter,
            "--require-hashes",
            "-r",
            str(requirements),
            cwd=isolated,
        )
        run(
            "uv",
            "pip",
            "install",
            "--python",
            interpreter,
            "--no-deps",
            str(wheels[0]),
            cwd=isolated,
        )
        run(interpreter, "-I", str(root / "tests/packaging/installed_probe.py"), cwd=isolated)
        installed = subprocess.check_output(
            ["uv", "pip", "list", "--python", interpreter, "--format", "json"],
            cwd=isolated,
            text=True,
            timeout=10,
        )

        distributions = {package["name"] for package in json.loads(installed)}

        assert "honeyforge" in distributions
        assert not {"attention-inbox", "attention-index", "honeyforge-dispatch"} & distributions

        # Invoke the installed console script, not a source module or editable fallback.
        entrypoint = subprocess.run(
            [str(venv / "bin" / "attention-server")],
            cwd=isolated,
            env={"ATTENTION_PUBLISH_TOKEN": "installed-startup-secret"},
            capture_output=True,
            text=True,
            timeout=10,
        )

        assert entrypoint.returncode == 1
        assert entrypoint.stdout == ""
        assert entrypoint.stderr.strip() == '{"error": "startup_failed"}'

        dispatch = subprocess.run(
            [str(venv / "bin" / "honeyforge-dispatch")],
            cwd=isolated,
            env={},
            capture_output=True,
            text=True,
            timeout=10,
        )

        assert dispatch.returncode == 1 and not dispatch.stdout
        assert "HONEYFORGE_DISPATCH_CONFIG" in dispatch.stderr

        actions = subprocess.check_output(
            [str(venv / "bin" / "honeyforge-dispatch-actions")],
            cwd=isolated,
            env={"DISPATCH_EVENT_ACTION": "edited"},
            text=True,
            timeout=10,
        )

        assert actions.strip() == "ignored"
        retention = subprocess.check_output(
            [str(venv / "bin" / "honeyforge-dispatch-retention")],
            cwd=isolated,
            env={"DISPATCH_MAINTENANCE_EVENT": "issues"},
            text=True,
            timeout=10,
        )

        assert retention.strip() == "ignored"
        network_probe(root, isolated, interpreter)

    print(f"Packaging artifacts (repository-relative): {work.relative_to(root)}")


if __name__ == "__main__":
    main()
