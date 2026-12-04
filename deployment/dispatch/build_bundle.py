"""Build the Linux x86-64 Dispatch Actions archive in the development container."""

import argparse
import hashlib
import importlib.metadata
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import cast

NAME = "honeyforge-dispatch-actions"
ROOT = Path(__file__).resolve().parents[2]
BUILD = Path(__file__).resolve().parent
PYTHON = Path("/usr/sbin/python3.13")
LIBPYTHON = Path("/usr/lib64/libpython3.13.so.1.0")
ZLIB_NOTICE_RPM = "zlib-ng-2.3.3-6.1.hum1.x86_64.rpm"
PYTHON_INPUTS = {
    PYTHON: "d68e37c999113aa31fb508dfa3872fb116fb2a52abc0d8a72a7e4cd08c710206",
    LIBPYTHON: "1806f78945a4e214fe0109f495e1aa103c84ad0b7b66e60254b964bee7187a95",
}


def command(*args: str) -> str:
    return subprocess.check_output(args, cwd=ROOT, text=True, timeout=30).strip()


def digest(file: Path) -> str:
    with file.open("rb") as contents:
        return hashlib.file_digest(contents, "sha256").hexdigest()


def require_digest(file: Path, expected: str) -> None:
    if digest(file) != expected:
        raise ValueError(f"SHA-256 does not match the build pin: {file}")


def unpack_tools(inputs: Path, destination: Path) -> None:
    for pin in (BUILD / "build-rpms.sha256").read_text().splitlines():
        expected, filename = pin.split()
        rpm = inputs / filename

        require_digest(rpm, expected)
        print(command("rpmkeys", "--checksig", str(rpm)), flush=True)

        with rpm.open("rb") as payload, tempfile.TemporaryFile() as unpacked:
            subprocess.run(
                ["rpm2archive", "--nocompression"],
                stdin=payload,
                stdout=unpacked,
                check=True,
                timeout=30,
            )
            unpacked.seek(0)

            with tarfile.open(fileobj=unpacked) as archive:
                archive.extractall(destination, filter="data")


def copy_notices(files: list[Path], destination: Path) -> None:
    if not files:
        raise ValueError(f"No license or notice files found for {destination.name}")

    destination.mkdir()

    for file in files:
        shutil.copyfile(file, destination / file.name)


def wheel_notices(venv: Path, licenses: Path) -> list[str]:
    site = venv / "lib/python3.13/site-packages"
    inventory: list[str] = []

    for wheel in sorted(importlib.metadata.distributions(path=[str(site)]), key=lambda d: d.name):
        name = wheel.name.lower().replace("_", "-")

        if name in {"altgraph", "setuptools"}:
            continue

        notice_files = [
            site / str(file)
            for file in wheel.files or ()
            if file.parts[0].endswith(".dist-info")
            and ("licenses" in file.parts or file.name.startswith(("LICENSE", "COPYING", "NOTICE")))
        ]

        copy_notices(notice_files, licenses / name)
        license_expression = wheel.metadata.get("License-Expression") or "see bundled notice"

        inventory.append(f"{name} {wheel.version}: {license_expression}")

    return inventory


def rpm_notices(package: str) -> list[Path]:
    return [Path(file) for file in command("rpm", "-qL", package).splitlines()]


def native_notices(bundle: Path, licenses: Path, tools: Path, rpm_inputs: Path) -> list[str]:
    inventory: list[str] = []
    seen: set[str] = set()

    for library in sorted((bundle / "_internal").glob("lib*.so*")):
        if library.is_symlink():
            continue

        source = Path("/usr/lib64") / library.name

        if digest(library) != digest(source):
            raise ValueError(f"Cannot bind {library.name} to a builder library")

        package = command("rpm", "-qf", "--qf", "%{NAME}", str(source.resolve()))
        data = command("rpm", "-q", "--qf", "%{NEVRA} | %{LICENSE} | %{SOURCERPM}", package)

        if package not in seen:
            if source == LIBPYTHON:
                files = [Path("/usr/lib64/python3.13/LICENSE.txt")]
            elif package == "libgomp":
                if command("rpm", "-q", "--qf", "%{SOURCERPM}", package) != command(
                    "rpm", "-q", "--qf", "%{SOURCERPM}", "libgcc"
                ):
                    raise ValueError("libgomp and its GCC runtime notices must match")

                files = rpm_notices("libgcc")
            elif package == "zlib-ng-compat":
                sibling = rpm_inputs / ZLIB_NOTICE_RPM

                if command("rpm", "-q", "--qf", "%{SOURCERPM}", package) != command(
                    "rpm", "-qp", "--qf", "%{SOURCERPM}", str(sibling)
                ):
                    raise ValueError("zlib-ng and its compatibility library must match")

                files = [tools / "usr/share/licenses/zlib-ng/LICENSE.md"]
            else:
                files = rpm_notices(package)

            copy_notices(files, licenses / package)
            seen.add(package)

        inventory.append(f"{library.name}: {digest(library)} | {data}")

    return inventory


def freeze(work: Path, rpm_inputs: Path, *, offline: bool) -> Path:
    tools = work / "tools"
    venv = work / "env"
    interpreter = venv / "bin/python"
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("UV_", "PYTHON", "LD_"))
    }

    unpack_tools(rpm_inputs, tools)
    subprocess.run(
        ["uv", "--no-config", "venv", "--no-python-downloads", "--python", str(PYTHON), str(venv)],
        env=env,
        check=True,
        timeout=30,
    )
    subprocess.run(
        [
            "uv",
            "--no-config",
            "pip",
            "install",
            "--default-index",
            "https://pypi.org/simple",
            "--require-hashes",
            "--only-binary",
            ":all:",
            "--no-deps",
            "--python",
            str(interpreter),
            "-r",
            str(BUILD / "bundle-requirements.txt"),
            *(["--offline"] if offline else []),
        ],
        env=env,
        check=True,
        timeout=90,
    )
    subprocess.run(["uv", "pip", "check", "--python", str(interpreter)], check=True, timeout=30)

    env.update(
        PATH=f"{tools / 'usr/bin'}:/usr/sbin:/usr/bin:/bin",
        LD_LIBRARY_PATH=str(tools / "usr/lib64"),
        DEBUGINFOD_URLS="",
        PYINSTALLER_CONFIG_DIR=str(work / "cache"),
    )
    subprocess.run(
        [
            str(interpreter),
            "-I",
            "-m",
            "PyInstaller",
            "--onedir",
            "--noupx",
            "--name",
            NAME,
            "--exclude-module",
            "setuptools",
            "--exclude-module",
            "readline",
            "--exclude-module",
            "pydantic.mypy",
            "--exclude-module",
            "pydantic.v1.mypy",
            "--exclude-module",
            "pydantic.v1._hypothesis_plugin",
            "--paths",
            str(ROOT / "src"),
            "--specpath",
            str(work),
            "--workpath",
            str(work / "analysis"),
            "--distpath",
            str(work / "dist"),
            str(BUILD / "bundle_entrypoint.py"),
        ],
        env=env,
        cwd=work,
        check=True,
        timeout=120,
    )

    bundle = work / "dist" / NAME
    licenses = bundle / "licenses"
    licenses.mkdir()
    shutil.copyfile(ROOT / "LICENSE.md", licenses / "honeyforge.md")
    inventory = wheel_notices(venv, licenses) + native_notices(bundle, licenses, tools, rpm_inputs)
    (licenses / "inventory.txt").write_text("\n".join(inventory) + "\n", encoding="utf-8")

    return bundle


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rpm_directory", type=Path)
    parser.add_argument("--offline", action="store_true", help="Use the verified uv wheel cache.")
    options = parser.parse_args()
    rpms = cast(Path, options.rpm_directory).resolve()

    if (platform.system(), platform.machine(), sys.version_info[:3]) != (
        "Linux",
        "x86_64",
        (3, 13, 18),
    ) or os.geteuid() == 0:
        raise SystemExit("Build as nonroot in the pinned Linux x86-64 development container.")

    for file, expected in PYTHON_INPUTS.items():
        require_digest(file, expected)

    command("rpm", "-V", "python3.13", "python3.13-libs")

    if command("uv", "--version").split()[:2] != ["uv", "0.13.7"]:
        raise SystemExit("Use the repository's pinned uv 0.13.7.")

    if command("git", "status", "--porcelain=v1", "--untracked-files=all"):
        raise SystemExit("Build from a clean checkout.")

    result = command("git", "rev-parse", "HEAD")
    output = ROOT / "output/dispatch" / result
    final = output / f"{NAME}-linux-x86_64.tar.gz"
    output.mkdir(parents=True, exist_ok=True)

    if final.exists():
        raise SystemExit(f"Archive already exists: {final}")

    with tempfile.TemporaryDirectory(prefix="bundle-", dir=output) as directory:
        work = Path(directory)
        bundle = freeze(work, rpms, offline=bool(options.offline))
        archive = work / final.name

        if command("git", "rev-parse", "HEAD") != result or command(
            "git", "status", "--porcelain=v1", "--untracked-files=all"
        ):
            raise SystemExit("The checkout changed during the build.")

        with tarfile.open(archive, "x:gz") as tar:
            tar.add(bundle, arcname=NAME)

        os.link(archive, final)

    print(f"{digest(final)}  {final.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
