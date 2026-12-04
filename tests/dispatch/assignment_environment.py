import asyncio
import json
import os
import subprocess
import sys
from collections.abc import AsyncGenerator, Generator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import NotRequired, TypedDict, cast
from urllib.parse import urlsplit

import httpx

from .forgejo_substitute import ForgejoSubstitute, write_settings

GIT_REPOSITORY = "personal/source-0.git"
FIRST_MARKER = "marker at pinned commit\n"
INSTRUCTIONS = "Fixture instructions: café\nPreserve trailing spaces.  \n"


class Invocation(TypedDict):
    parent: str
    checkout: str
    instructions: str
    original_marker: str
    head: NotRequired[str]
    pid: NotRequired[int]


def git(directory: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(directory), *args],
        env={
            "PATH": "/usr/bin:/bin",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_AUTHOR_NAME": "Fixture",
            "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
            "GIT_COMMITTER_NAME": "Fixture",
            "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
        },
        text=True,
        timeout=10,
    ).strip()


@dataclass
class ActionsForgejoSubstitute(ForgejoSubstitute):
    """Real disposable Git via git-http-backend; modeled Forgejo REST/packages."""

    git_root: Path = Path()
    git_requests: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])
    packets: dict[str, bytes] = field(default_factory=dict[str, bytes])
    reject_source: bool = False
    reject_packet: bool = False
    lose_packet_ack: bool = False
    packet_read_status: int | None = None
    packet_delete_status: int | None = None
    keep_deleted_packet: bool = False

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path

        if request.method == "GET" and "/git/commits/" in path:
            self.requests.append((request.method, path))
            assert request.headers["Authorization"] == "token substitute-private-token"

            if self.source_status != 200:
                return httpx.Response(self.source_status)

            commit = path.rsplit("/", 1)[1]
            process = subprocess.run(
                [
                    "git",
                    "-C",
                    str(self.git_root / GIT_REPOSITORY),
                    "cat-file",
                    "-t",
                    commit,
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )
            status = 200 if process.stdout.strip() == "commit" else 404
            return httpx.Response(status, json={"sha": commit})

        if not path.startswith("/api/packages/operator/generic/dispatch-result/"):
            return super().handle(request)

        self.requests.append((request.method, path))
        assert request.headers["Authorization"] == "token substitute-private-token"

        if request.method == "PUT":
            if self.reject_packet:
                return httpx.Response(503)

            assert path not in self.packets
            self.packets[path] = request.content
            return httpx.Response(503 if self.lose_packet_ack else 201)

        if request.method == "DELETE":
            if self.packet_delete_status is not None:
                return httpx.Response(self.packet_delete_status)

            if path not in self.packets:
                return httpx.Response(404)

            if not self.keep_deleted_packet:
                del self.packets[path]

            return httpx.Response(204)

        assert request.method == "GET"

        if self.packet_read_status is not None:
            return httpx.Response(self.packet_read_status)

        if path not in self.packets:
            return httpx.Response(404)

        return httpx.Response(200, content=self.packets[path])

    def handle_git(
        self, method: str, target: str, headers: dict[str, str], data: bytes
    ) -> tuple[int, dict[str, str], bytes]:
        self.git_requests.append((method, target))
        assert headers.get("Authorization") == (
            "Basic b3BlcmF0b3I6c3Vic3RpdHV0ZS1wcml2YXRlLXRva2Vu"
        )

        if self.reject_source and "git-receive-pack" in target:
            return 403, {}, b""

        url = urlsplit(target)
        content = subprocess.check_output(
            ["git", "http-backend"],
            input=data,
            env={
                "PATH": "/usr/bin:/bin",
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": "/dev/null",
                "GIT_PROJECT_ROOT": str(self.git_root),
                "GIT_HTTP_EXPORT_ALL": "1",
                "REQUEST_METHOD": method,
                "PATH_INFO": url.path,
                "QUERY_STRING": url.query,
                "CONTENT_TYPE": headers.get("Content-Type", ""),
                "CONTENT_LENGTH": str(len(data)),
                "HTTP_CONTENT_ENCODING": headers.get("Content-Encoding", ""),
                "HTTP_GIT_PROTOCOL": headers.get("Git-Protocol", ""),
                "REMOTE_USER": "operator",
            },
            timeout=10,
        )

        raw_headers, body = content.split(b"\r\n\r\n", maxsplit=1)
        cgi_headers = dict(
            line.split(": ", maxsplit=1) for line in raw_headers.decode().splitlines()
        )

        return int(cgi_headers.pop("Status", "200").split()[0]), cgi_headers, body


@contextmanager
def serve_forgejo(substitute: ActionsForgejoSubstitute) -> Generator[str]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self._reply()

        def do_POST(self) -> None:
            self._reply()

        def do_PUT(self) -> None:
            self._reply()

        def do_DELETE(self) -> None:
            self._reply()

        def _reply(self) -> None:
            content = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            headers = dict(self.headers)

            if self.path.startswith("/" + GIT_REPOSITORY + "/"):
                code, headers, body = substitute.handle_git(
                    self.command, self.path, headers, content
                )
            else:
                response = substitute.handle(
                    httpx.Request(
                        self.command,
                        "http://127.0.0.1" + self.path,
                        headers=headers,
                        content=content,
                    )
                )
                code, headers, body = response.status_code, {}, response.content

            self.send_response(code)

            for key, value in headers.items():
                self.send_header(key, value)

            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@dataclass
class AssignmentEnvironment:
    directory: Path
    config: Path
    origin: str
    substitute: ActionsForgejoSubstitute

    @property
    def pinned(self) -> str:
        return self.substitute.commit_response

    @property
    def remote(self) -> Path:
        return self.substitute.git_root / GIT_REPOSITORY

    @property
    def invocations(self) -> list[Invocation]:
        log = self.directory / "invocations.jsonl"

        if not log.exists():
            return []

        return [cast(Invocation, json.loads(line)) for line in log.read_text().splitlines()]

    def event(self, issue: int = 1, **fields: str) -> dict[str, str]:
        if "HONEYFORGE_TEST_ACTIONS_EXECUTABLE" in os.environ:
            # Git and the launcher still use the supervisor's explicit child environments.
            fields = {"PATH": str(self.directory / "no-commands"), **fields}

        return {
            "HONEYFORGE_DISPATCH_CONFIG": str(self.config),
            "DISPATCH_EVENT_ACTION": "label_updated",
            "DISPATCH_EVENT_REPOSITORY": "operator/dispatch",
            "DISPATCH_EVENT_ISSUE": str(issue),
            "DISPATCH_EVENT_ACTOR": "23",
            "DISPATCH_EVENT_LABEL": "7",
            **fields,
        }

    @property
    def command(self) -> str:
        candidate = os.environ.get("HONEYFORGE_TEST_ACTIONS_EXECUTABLE")

        if candidate is not None:
            executable = Path(candidate)

            if not executable.is_absolute():
                raise ValueError("HONEYFORGE_TEST_ACTIONS_EXECUTABLE must be an absolute path")

            return str(executable)

        return str(Path(sys.executable).parent / "honeyforge-dispatch-actions")

    @asynccontextmanager
    async def start_actions(self) -> AsyncGenerator[asyncio.subprocess.Process]:
        process = await asyncio.create_subprocess_exec(
            self.command,
            cwd=self.directory,
            env=self.event(),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        try:
            yield process
        finally:
            if process.returncode is None:
                process.terminate()

                try:
                    await asyncio.wait_for(process.communicate(), timeout=10)
                except TimeoutError:
                    process.kill()
                    await process.communicate()

    def deliver(self, issue: int = 1, /, **fields: str) -> str:
        process = subprocess.run(
            [self.command],
            env=self.event(issue, **fields),
            cwd=self.directory,
            capture_output=True,
            text=True,
            check=True,
            timeout=20,
        )
        return process.stdout.strip()


@contextmanager
def assignment_environment(directory: Path, mode: str = "good") -> Generator[AssignmentEnvironment]:
    seed = directory / "seed"
    seed.mkdir()
    git(seed, "init", "--quiet", "--initial-branch=main")
    marker = seed / "marker.txt"
    marker.write_text(FIRST_MARKER)
    git(seed, "add", "marker.txt")
    git(seed, "commit", "-m", "Pinned fixture")
    pinned = git(seed, "rev-parse", "HEAD")
    marker.write_text("default branch advanced\n")
    git(seed, "commit", "-am", "Advance the default branch beyond the pinned input")

    git_root = directory / "git"
    remote = git_root / GIT_REPOSITORY
    remote.parent.mkdir(parents=True)
    git(directory, "clone", "--quiet", "--bare", str(seed), str(remote))
    storage = directory / "private"
    storage.mkdir(mode=0o700)
    substitute = ActionsForgejoSubstitute(git_root=git_root, commit_response=pinned)

    with serve_forgejo(substitute) as origin:
        config = write_settings(directory)
        settings: dict[str, object] = json.loads(config.read_text())
        task = Path(__file__).with_name("assignment_task.py")
        command = (
            [sys.executable, str(task.with_name("task_isolation.py")), str(task)]
            if mode == "isolated"
            else [sys.executable, str(task), mode]
        )

        settings.update(
            base_url=origin,
            git_username="operator",
            execution={
                "authorized_actors": [23],
                "storage": str(storage),
                "command": [*command, str(directory / "invocations.jsonl")],
            },
        )
        config.write_text(json.dumps(settings))
        yield AssignmentEnvironment(directory, config, origin, substitute)
