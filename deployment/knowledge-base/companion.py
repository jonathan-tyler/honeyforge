"""Run a new disposable SilverBullet companion from the host."""

import argparse
import base64
import os
import secrets
import signal
import socket
import subprocess
from contextlib import ExitStack
from pathlib import Path
from types import FrameType
from typing import cast

from silverbullet_http import SilverBullet, require
from verify_space import verify_space

DIRECTORY = Path(__file__).resolve().parent
ENGINE = DIRECTORY / "isolated-podman"
FIXTURE = DIRECTORY / "fixture"
IMAGE = (
    "ghcr.io/silverbulletmd/silverbullet"
    "@sha256:e047adef63fadd9110e3433ac439cfe5477eea6f972bd1ab2cc908684c5ddfa9"
)
OWNER_LABEL = "local.knowledge-base.fixture"
USERNAME = "fixture-admin"


def engine(*arguments: str) -> str:
    return subprocess.run(
        [ENGINE, *arguments], check=True, text=True, stdout=subprocess.PIPE, timeout=120
    ).stdout.strip()


def exists(kind: str, identity: str) -> bool:
    result = subprocess.run([ENGINE, kind, "exists", identity], check=False, timeout=10)
    require(result.returncode in (0, 1), f"Could not check {kind} identity: {identity}")
    return result.returncode == 0


def remove_owned(kind: str, project: str) -> None:
    if not exists(kind, project):
        return

    labels = ".Config.Labels" if kind == "container" else ".Labels"
    owner = engine(kind, "inspect", "--format", f'{{{{index {labels} "{OWNER_LABEL}"}}}}', project)
    require(owner == project, f"Refusing to remove an unowned {kind}: {project}")
    identity = project

    if kind == "container":
        identity = engine(kind, "inspect", "--format", "{{.Id}}", project)

        if engine(kind, "inspect", "--format", "{{.State.Running}}", identity) == "true":
            engine("stop", "--time", "5", identity)
    elif kind == "network":
        identity = engine(kind, "inspect", "--format", "{{.ID}}", project)

    engine(kind, "rm", identity)
    require(not exists(kind, identity), f"{kind} still exists: {identity}")
    print(f"Removed {kind}: {identity}", flush=True)


def seed(volume: Path) -> None:
    for source in sorted(FIXTURE.rglob("*")):
        if not source.is_file():
            continue

        relative = source.relative_to(FIXTURE)
        data = source.read_bytes()

        if relative.suffix == ".base64":
            relative = relative.with_suffix("")
            data = base64.b64decode(data.strip(), validate=True)

        target = volume / relative
        target.parent.mkdir(parents=True, exist_ok=True)

        try:
            with target.open("xb") as output:
                output.write(data)
        except FileExistsError:
            continue


def available_port(port: int = 0) -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", port))
        return cast(tuple[str, int], listener.getsockname())[1]


def start_companion(cleanup: ExitStack, project: str, port: int) -> tuple[str, Path]:
    require(
        engine("info", "--format", "{{.Host.Security.Rootless}}") == "true",
        "Expected local rootless Podman",
    )
    engine("pull", "--platform=linux/amd64", IMAGE)
    image = engine("image", "inspect", "--format", "{{.Os}}/{{.Architecture}} {{.Id}}", IMAGE)
    require(image.startswith("linux/amd64 "), "Unexpected companion image platform")
    label = f"{OWNER_LABEL}={project}"

    for kind in ("network", "volume", "container"):
        require(not exists(kind, project), f"{kind} name already exists: {project}")
        cleanup.callback(remove_owned, kind, project)

    engine("network", "create", "--internal", "--label", label, project)
    network = engine("network", "inspect", "--format", "{{.ID}}", project)
    engine("volume", "create", "--label", label, project)

    volume = Path(engine("volume", "inspect", "--format", "{{.Mountpoint}}", project))
    require(
        volume.is_absolute() and volume.is_dir() and volume.stat().st_uid == os.getuid(),
        "Expected an owned local fixture volume",
    )
    require(not any(volume.iterdir()), "Expected a fresh empty fixture volume")
    seed(volume)

    identity = engine(
        "create",
        "--name",
        project,
        "--label",
        label,
        "--platform=linux/amd64",
        "--pull=never",
        "--network",
        project,
        "--publish",
        f"127.0.0.1:{port}:3000",
        "--volume",
        f"{project}:/data",
        "--userns=keep-id:uid=1000,gid=1000",
        "--user=1000:1000",
        "--cap-drop=all",
        "--security-opt=no-new-privileges",
        "--env=HOME=/data",
        "--env=SB_UPDATE_CHECK=0",
        "--env=SB_DISABLE_SERVICE_WORKER=1",
        IMAGE,
    )

    mounts = engine(
        "inspect",
        "--format",
        "{{range .Mounts}}{{.Type}} {{.Name}} {{.Destination}}{{println}}{{end}}",
        identity,
    )
    require(mounts == f"volume {project} /data", f"Unexpected companion mount set: {mounts}")
    require(available_port(port) == port, "Loopback port is no longer available")
    listeners = subprocess.check_output(["ss", "-H", "-ltn", f"sport = :{port}"], text=True)
    require(not listeners, f"Listener conflict for port {port}")

    print(f"Companion project and volume: {project}; network: {network}", flush=True)
    print(f"Companion container: {identity}; image: {IMAGE} ({image})", flush=True)
    print(f"Companion pre-start mount: {mounts}; loopback port {port} available", flush=True)

    engine("start", identity)
    check_port(identity, port)
    return identity, volume


def check_port(identity: str, port: int) -> None:
    mapping = engine("port", identity)
    require(mapping == f"3000/tcp -> 127.0.0.1:{port}", f"Unexpected port mapping: {mapping}")
    listeners = subprocess.check_output(["ss", "-H", "-ltn", f"sport = :{port}"], text=True)
    addresses = {line.split()[3] for line in listeners.splitlines()}
    require(addresses == {f"127.0.0.1:{port}"}, f"Unexpected listening addresses: {addresses}")
    print(f"Loopback-only listener verified: 127.0.0.1:{port}", flush=True)


def stop_on_signal(_signal: int, _frame: FrameType | None) -> None:
    raise KeyboardInterrupt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke", action="store_true", help="verify, restart, verify and clean up")
    args = parser.parse_args()

    signal.signal(signal.SIGTERM, stop_on_signal)
    project = f"knowledge-base-{secrets.token_hex(8)}"
    port = available_port()
    server = SilverBullet(port)
    password = secrets.token_urlsafe(24)

    def restart(identity: str) -> None:
        engine("restart", "--time", "5", identity)
        check_port(identity, port)
        server.ready("/.well-known/oauth-protected-resource/.mcp")

    with ExitStack() as cleanup:
        identity, volume = start_companion(cleanup, project, port)
        server.setup(USERNAME, password)

        if args.smoke:
            verify_space(
                server,
                USERNAME,
                password,
                FIXTURE,
                volume,
                lambda: seed(volume),
                lambda: restart(identity),
            )
        else:
            print(f"Open {server.origin}/notes/ in a browser.", flush=True)
            print(f"Disposable login: {USERNAME} / {password}", flush=True)
            print("Press Ctrl+C to remove the companion, network and volume.", flush=True)

            while True:
                signal.pause()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit(130) from None
