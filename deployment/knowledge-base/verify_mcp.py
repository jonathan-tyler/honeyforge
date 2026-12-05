"""Provision a private fixture and check it from an owned Knowledge Base Dev Container."""

import argparse
import base64
import json
import re
import secrets
import signal
import subprocess
import time
from contextlib import ExitStack
from hashlib import sha256
from ipaddress import IPv4Address
from pathlib import Path
from typing import cast

from companion import (
    ENGINE,
    FIXTURE,
    USERNAME,
    available_port,
    engine,
    start_companion,
    stop_on_signal,
)
from silverbullet_http import SilverBullet, as_object, as_text, require

ADMIN = "/.dashboard/api/admin"
READER = "fixture-reader"
WRITER = "fixture-writer"
SEARCH: dict[str, object] = {"query": "log", "mode": "words", "scope": "pages", "limit": 10}
MEDIA = "notes/media/field-mark.gif"


def provision_grants(server: SilverBullet) -> dict[str, str]:
    for name in (READER, WRITER):
        created = server.request(
            f"{ADMIN}/users",
            data={"username": name, "password": secrets.token_urlsafe(24), "admin": False},
            browser=True,
        )

        created.expect(200, "Create a non-admin fixture identity")

    membership = server.request(
        f"{ADMIN}/spaces/fixture-notes",
        method="PATCH",
        data={"members": {READER: {"role": "read"}, WRITER: {"role": "write"}}},
        browser=True,
    )

    membership.expect(200, "Grant separate read and write memberships in the notes space")
    grants: dict[str, str] = {}

    for name in (READER, WRITER):
        issued = server.request(
            f"{ADMIN}/users/{name}/tokens", data={"name": "honeyforge-proof"}, browser=True
        )

        issued.expect(200, "Issue a fixture identity token")
        grants[name] = as_text(issued.json()["token"])

    return grants


def workspace(container: str) -> str:
    require(bool(re.fullmatch(r"[a-f0-9]{64}", container)), "Use the full command container ID")
    root = Path(__file__).resolve().parents[2]
    target = f"/workspaces/{root.name}"
    declared = engine(
        "inspect", "--format", '{{index .Config.Labels "devcontainer.local_folder"}}', container
    )
    subject = engine(
        "inspect", "--format", '{{index .Config.Labels "local.knowledge-base.dev"}}', container
    )
    mounts = engine(
        "inspect",
        "--format",
        "{{range .Mounts}}{{.Type}} {{.Source}} {{.Destination}}{{println}}{{end}}",
        container,
    )

    require(
        declared == str(root) and subject.startswith("knowledge-base-"), "Wrong command subject"
    )
    require(mounts == f"bind {root} {target}", "Expected only the checkout bind")
    require(not engine("port", container), "Command workspace must not publish any ports")

    networks = engine(
        "inspect",
        "--format",
        "{{range $name, $net := .NetworkSettings.Networks}}{{$name}}{{println}}{{end}}",
        container,
    )
    bridge_owner = engine(
        "network", "inspect", "--format", '{{index .Labels "local.knowledge-base.dev"}}', subject
    )

    require(networks == subject and bridge_owner == subject, "Expected a dedicated command bridge")
    require(
        engine("inspect", "--format", "{{.State.Running}}", container) == "true",
        "Start the owned command workspace first",
    )
    return target


def verify_bytes(volume: Path, expected: dict[str, bytes]) -> None:
    for name, exact in expected.items():
        require((volume / name).read_bytes() == exact, f"Fixture bytes differ for {name}")


def wait_for_index(
    server: SilverBullet, space: str, expected: set[str], *, token: str | None = None
) -> None:
    deadline = time.monotonic() + 20

    # A ready HTTP server may still be indexing its newly mounted pages.
    while time.monotonic() < deadline:
        result = server.request(
            f"/{space}/.search/query", data=SEARCH, browser=token is None, token=token
        )

        if result.status not in {409, 429}:
            result.expect(200, "Query the seeded search index")
            data = result.json()
            items = data.get("items")

            if isinstance(items, list) and data.get("partial") is False:
                pages = {as_text(as_object(hit)["page"]) for hit in cast(list[object], items)}

                if pages == expected:
                    return

        time.sleep(0.25)

    raise RuntimeError(f"Seeded {space} search did not return the expected pages before timeout")


def verify(container: str) -> None:
    workdir = workspace(container)
    expected = {
        "notes/garden.md": (FIXTURE / "notes/garden.md").read_bytes(),
        "notes/observatory.md": (FIXTURE / "notes/observatory.md").read_bytes(),
        "decoy/decoy.md": (FIXTURE / "decoy/decoy.md").read_bytes(),
        MEDIA: base64.b64decode((FIXTURE / f"{MEDIA}.base64").read_bytes().strip(), validate=True),
    }
    port = available_port()
    server = SilverBullet(port)
    project = f"knowledge-base-{secrets.token_hex(8)}"
    password = secrets.token_urlsafe(24)

    with ExitStack() as cleanup:
        identity, volume = start_companion(cleanup, project, port)
        engine(
            "exec",
            identity,
            "sh",
            "-ec",
            "if grep -Eq 'subscription|rhsm|entitlement|podman\\.sock|docker\\.sock' "
            '/proc/self/mountinfo; then exit 1; else test "$?" -eq 1; fi',
        )

        print("Fixture mount table: no credential or engine-socket mounts", flush=True)
        verify_bytes(volume, expected)
        server.setup(USERNAME, password)
        server.sign_in(USERNAME, password)
        server.request("/notes/.search/status").expect(401, "Anonymous notes search")
        wait_for_index(server, "decoy", {"decoy"})
        grants = provision_grants(server)
        wait_for_index(server, "notes", {"garden", "observatory"}, token=grants[READER])

        for route, data in (
            ("/decoy/.search/query", SEARCH),
            ("/decoy/.fs/decoy.md", None),
            ("/notes/.revisions/_activity", None),
            (f"{ADMIN}/users", None),
        ):
            # The activity route is write-gated, but this request cannot mutate a file.
            server.request(route, data=data, token=grants[READER]).expect(
                403, f"Reader denied at {route}"
            )

        for route in ("/decoy/.fs/decoy.md", "/decoy/.revisions/_activity", f"{ADMIN}/users"):
            server.request(route, token=grants[WRITER]).expect(403, f"Writer denied at {route}")

        print(
            "Provider: decoy matches independently; anonymous search 401; "
            "reader decoy search/read, write-gated activity and admin all 403; "
            "writer decoy read, write-gated activity and admin all 403",
            flush=True,
        )
        ip = IPv4Address(
            engine(
                "inspect",
                "--format",
                f'{{{{(index .NetworkSettings.Networks "{project}").IPAddress}}}}',
                identity,
            )
        )
        engine("network", "connect", project, container)
        cleanup.callback(engine, "network", "disconnect", project, container)

        configuration = {
            "KNOWLEDGE_BASE_SPACE_URL": f"http://{ip}:3000/notes",
            "KNOWLEDGE_BASE_READER_TOKEN": grants[READER],
            "KNOWLEDGE_BASE_CONTROL_TOKEN": secrets.token_urlsafe(24),
            "KNOWLEDGE_BASE_WRITER_TOKEN": grants[WRITER],
            "KNOWLEDGE_BASE_WRITE_CONTROL_TOKEN": secrets.token_urlsafe(24),
        }

        with subprocess.Popen(
            [
                ENGINE,
                "exec",
                "-i",
                "--workdir",
                workdir,
                container,
                ".venv/bin/python",
                "-B",
                "tests/composition/live_knowledge_base.py",
            ],
            stdin=subprocess.PIPE,
            text=True,
        ) as process:
            try:
                process.communicate(json.dumps(configuration), timeout=90)
                require(process.returncode == 0, "The FastMCP integration check failed")
            finally:
                if process.poll() is None:
                    process.terminate()

        verify_bytes(
            volume,
            expected
            | {
                "notes/observatory.md": (
                    b"# Observatory log\n\nAn independently saved telescope booking.\n"
                ),
                "notes/occupied.md": b"# Independently created note\n",
                "notes/field/field-report.md": (
                    b"# Field report\n\nThe blue marker is near the gate.\n\n"
                    b"![](../media/field-mark.gif)\n"
                ),
            },
        )

        media = tuple(
            str(file.relative_to(volume))
            for file in (volume / "notes").rglob("*.gif")
            if file.is_file()
        )

        require(media == (MEDIA,), "Expected exactly one fixture GIF")

        print(
            "Independent fixture volume readback: exact created/edited/linked note, both "
            "intervening writes preserved, original garden and decoy unchanged; "
            f"one GIF with verified SHA-256 {sha256(expected[MEDIA]).hexdigest()}",
            flush=True,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command_container")
    args = parser.parse_args()

    signal.signal(signal.SIGTERM, stop_on_signal)
    verify(args.command_container)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit(130) from None
