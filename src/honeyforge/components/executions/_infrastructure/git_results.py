import base64
import re
import subprocess
from pathlib import Path

from .._core.attempt_records import ExecutionUnavailable
from .._core.execute import PublishedSource
from .._core.execution_contracts import ExecutionTarget

GIT_ENV = {
    "PATH": "/usr/bin:/bin",
    "LANG": "C.UTF-8",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_NO_REPLACE_OBJECTS": "1",
}


def git(
    *args: str,
    directory: Path | None = None,
    auth: str | None = None,
    local: bool = False,
    allow_failure: bool = False,
) -> str:
    environment = dict(GIT_ENV)

    if auth is not None:
        environment.update(
            GIT_CONFIG_COUNT="1",
            GIT_CONFIG_KEY_0="http.extraHeader",
            GIT_CONFIG_VALUE_0=auth,
        )

    try:
        result = subprocess.run(
            [
                "git",
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "core.fsmonitor=false",
                "-c",
                "http.followRedirects=false",
                "-c",
                "protocol.allow=never",
                "-c",
                "protocol.https.allow=always",
                "-c",
                "protocol.http.allow=always",
                "-c",
                f"protocol.file.allow={'always' if local else 'never'}",
                *args,
            ],
            cwd=directory,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise ExecutionUnavailable("Git operation could not be observed") from None

    if result.returncode:
        if allow_failure and result.returncode == 1:
            return ""

        raise ExecutionUnavailable("Git operation was not confirmed")

    try:
        return result.stdout.decode("ascii").strip()
    except UnicodeDecodeError:
        raise ExecutionUnavailable("Git response could not be read") from None


class ForgejoGit:
    def __init__(self, origin: str, username: str, token: str) -> None:
        self._origin = origin
        basic = base64.b64encode(f"{username}:{token}".encode()).decode("ascii")
        self._auth = f"Authorization: Basic {basic}"

    def _location(self, attempt: ExecutionTarget) -> str:
        return f"{self._origin}/{attempt.repository}"

    def fetch(self, attempt: ExecutionTarget, bare: Path) -> None:
        pinned = attempt.source_commit
        git(
            "fetch",
            "--quiet",
            "--no-tags",
            self._location(attempt) + ".git",
            pinned,
            directory=bare,
            auth=self._auth,
        )
        observed = git("rev-parse", "--verify", "FETCH_HEAD^{commit}", directory=bare)

        if observed != pinned:
            raise ExecutionUnavailable("Pinned commit could not be checked out")

        git("update-ref", "refs/heads/input", pinned, directory=bare)

    def publish(self, attempt: ExecutionTarget, bare: Path, head: str) -> None:
        # An empty expected value permits creation only, never moving an existing ref.
        git(
            "push",
            "--quiet",
            f"--force-with-lease={attempt.result_ref}:",
            self._location(attempt) + ".git",
            f"{head}:{attempt.result_ref}",
            directory=bare,
            auth=self._auth,
        )

    def read(self, attempt: ExecutionTarget) -> PublishedSource | None:
        location = self._location(attempt)
        observed = git(
            "ls-remote",
            "--refs",
            "--",
            location + ".git",
            attempt.result_ref,
            directory=Path("/"),
            auth=self._auth,
        )

        if not observed:
            return None

        head, separator, ref = observed.partition("\t")

        if (
            not separator
            or ref != attempt.result_ref
            or not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", head)
        ):
            raise ExecutionUnavailable("Published Git ref could not be verified")

        return PublishedSource(location, head)
