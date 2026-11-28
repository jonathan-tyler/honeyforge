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
                [sys.executable, "-m", "pytest", "-q", "runtime/network_tests.py"],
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
    output = root.parent / "output/attention-inbox/packaging"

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
            "runtime",
            "docs",
            "CONTEXT.md",
            "NOTICE.md",
            "pyproject.toml",
            "uv.lock",
            "PKG-INFO",
        }

        assert all(Path(name).parts[1] in allowed_roots for name in archive.getnames())
        assert not any("attention_index" in Path(name).parts[1:] for name in archive.getnames())

        notice = next(name for name in archive.getnames() if Path(name).name == "NOTICE.md")
        notice_file = archive.extractfile(notice)

        assert notice_file is not None
        assert notice_file.read() == (root / "NOTICE.md").read_bytes()

    with zipfile.ZipFile(wheels[0]) as archive:
        names = archive.namelist()

        assert "attention_inbox/apps/server/main.py" in names
        assert "attention_inbox/apps/server/inbox_controller.py" in names
        assert "attention_inbox/apps/server/inbox_mcp.py" in names
        assert "attention_inbox/components/attention_inbox/attention_inbox_component.py" in names
        assert not any(name.startswith("attention_index/") for name in names)
        assert not any(name.startswith("attention_inbox/server/") for name in names)

        metadata = [name for name in names if name.endswith(".dist-info/METADATA")]
        notices = [name for name in names if name.endswith(".dist-info/licenses/NOTICE.md")]

        assert len(metadata) == 1
        assert len(notices) == 1
        assert b"\nName: attention-inbox\n" in archive.read(metadata[0])
        assert archive.read(notices[0]) == (root / "NOTICE.md").read_bytes()
        assert not any(name.startswith("agent_services/") for name in names)
        assert not any("/tests/" in name or name.startswith("architecture/") for name in names)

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

        assert "attention-inbox" in distributions
        assert "attention-index" not in distributions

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
        network_probe(root, isolated, interpreter)

    print(f"Packaging artifacts (repository-relative): {work.relative_to(root.parent)}")


if __name__ == "__main__":
    main()
