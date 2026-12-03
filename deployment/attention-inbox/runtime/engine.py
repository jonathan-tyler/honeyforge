"""Fail-closed access to the CI/CD container's explicitly mounted rootless engine."""

import json
import os
import stat
import subprocess
from pathlib import Path
from typing import Never, cast

SOCKET = Path("/run/attention-podman.sock")
COMMAND = ["podman-remote", "--url", "unix://" + str(SOCKET)]


def observed(value: object, *, text: bool = False) -> str:
    """Describe selected scalars only, never dump an engine metadata object."""
    if value is None or type(value) in (bool, int):
        return json.dumps(value)

    if text and isinstance(value, str):
        if ("://" in value and not value.startswith("unix:///")) or "?" in value or "#" in value:
            return "str (unsupported address; value redacted)"

        return json.dumps(value[:256]) + (" (truncated)" if len(value) > 256 else "")

    return type(value).__name__


def reject(condition: str, expected: str, value: object, *, text: bool = False) -> Never:
    raise ValueError(
        f"Engine preflight {condition}: expected={expected}; observed={observed(value, text=text)}"
    ) from None


def object_value(value: object, condition: str = "metadata") -> dict[str, object]:
    if not isinstance(value, dict):
        reject(condition, "object", value)

    return cast(dict[str, object], value)


def validate_socket_source(source: str) -> None:
    if (
        not source.startswith("/")
        or any(part in ("", ".", "..") for part in source[1:].split("/"))
        or any(char in "%?#\\" or char.isspace() or not char.isprintable() for char in source)
    ):
        reject(
            "declared_socket_source", "unambiguous literal absolute socket path", source, text=True
        )


def validate_identity(info: object, uid: int, source: str) -> dict[str, object]:
    if type(uid) is not int or uid <= 0:
        reject("declared_uid", "positive nonzero integer", uid)

    validate_socket_source(source)

    host = object_value(object_value(info, "info").get("host"), "host")
    security = object_value(host.get("security"), "host.security")

    if security.get("rootless") is not True:
        reject("host.security.rootless", "true (boolean)", security.get("rootless"))

    socket = object_value(host.get("remoteSocket"), "host.remoteSocket")

    # Recognize the local URI spelling without parsing, decoding or normalizing its path.
    uri_matches = socket.get("path") == "unix://" + source and all(
        char.isascii() and (char.isalnum() or char in "/-._~!$&'()*+,;=:@") for char in source
    )

    if socket.get("path") != source and not uri_matches:
        reject(
            "host.remoteSocket.path",
            observed(source, text=True) + " (literal path or authority-free unix:// URI)",
            socket.get("path"),
            text=True,
        )

    mappings = object_value(host.get("idMappings"), "host.idMappings")
    uidmap = mappings.get("uidmap")

    if not isinstance(uidmap, list):
        reject("host.idMappings.uidmap", "list", uidmap)

    entries = cast(list[object], uidmap)
    rows: list[dict[str, int]] = []

    for index, entry in enumerate(entries):
        condition = f"host.idMappings.uidmap[{index}]"
        row = object_value(entry, condition)
        values: dict[str, int] = {}

        for field in ("container_id", "host_id", "size"):
            value = row.get(field)

            if type(value) is not int or value < (1 if field == "size" else 0):
                reject(f"{condition}.{field}", "positive size or nonnegative integer ID", value)

            values[field] = value

        for previous in rows:
            for field in ("container_id", "host_id"):
                if (
                    values[field] < previous[field] + previous["size"]
                    and previous[field] < values[field] + values["size"]
                ):
                    reject(
                        f"{condition}.{field}",
                        "nonoverlapping UID ranges",
                        values[field],
                    )

        rows.append(values)

    if not any(
        row["container_id"] == 0 and row["host_id"] == uid and row["size"] == 1 for row in rows
    ):
        owners = [row for row in rows if row["container_id"] == 0]
        detail = json.dumps(owners[0]) if owners else "missing"

        reject(
            "host.idMappings.uidmap.owner",
            f"container_id=0 host_id={uid} size=1",
            detail,
            text=True,
        )

    return {"uid": uid, "source": source, "rootless": True, "uidmap": entries}


def engine_metadata(operation: str) -> object:
    try:
        output = subprocess.check_output(
            [*COMMAND, operation, "--format=json"], text=True, timeout=30, stderr=subprocess.PIPE
        )
    except subprocess.CalledProcessError as error:
        reject(f"{operation}.command.exit", "0; inspect selected socket access", error.returncode)
    except subprocess.TimeoutExpired:
        raise ValueError(
            f"Engine preflight {operation}.command: timed out after 30 seconds"
        ) from None
    except OSError as error:
        raise ValueError(
            f"Engine preflight {operation}.command: cannot execute client; errno={error.errno}"
        ) from None
    except UnicodeError:
        raise ValueError(f"Engine preflight {operation}.encoding: expected UTF-8 text") from None

    try:
        return cast(object, json.loads(output))
    except ValueError:
        raise ValueError(f"Engine preflight {operation}.json: expected valid JSON") from None


def preflight() -> dict[str, object]:
    declared_uid = os.environ.get("ATTENTION_ENGINE_UID")

    if declared_uid is None or not declared_uid.isascii() or not declared_uid.isdecimal():
        reject("ATTENTION_ENGINE_UID", "nonempty decimal UID", declared_uid)

    try:
        uid = int(declared_uid)
    except ValueError:
        raise ValueError(
            "Engine preflight ATTENTION_ENGINE_UID: decimal UID is too large"
        ) from None

    if uid <= 0:
        reject("declared_uid", "positive nonzero integer", uid)

    source = os.environ.get("ATTENTION_ENGINE_SOCKET_SOURCE")

    if source is None:
        reject("ATTENTION_ENGINE_SOCKET_SOURCE", "absolute socket source path", source)

    validate_socket_source(source)

    runner_uid = os.geteuid()

    if runner_uid != uid:
        reject("runner_uid", str(uid), runner_uid)

    try:
        metadata = SOCKET.stat()
    except OSError as error:
        raise ValueError(
            f"Engine preflight mounted_socket.stat: expected={SOCKET}; errno={error.errno}"
        ) from None

    if not stat.S_ISSOCK(metadata.st_mode):
        reject("mounted_socket.type", "Unix socket", stat.S_IFMT(metadata.st_mode))

    if metadata.st_uid != uid:
        reject("mounted_socket.owner_uid", str(uid), metadata.st_uid)

    if not os.access(SOCKET, os.R_OK | os.W_OK):
        reject("mounted_socket.access", "read/write allowed", False)

    version = engine_metadata("version")

    for side in ("Client", "Server"):
        value = object_value(object_value(version, "version").get(side), f"version.{side}").get(
            "Version"
        )

        if not isinstance(value, str) or not value.startswith("5."):
            major = value.split(".", 1)[0] if isinstance(value, str) else ""
            observation = (
                int(major) if major.isascii() and major.isdecimal() and len(major) < 4 else value
            )

            reject(f"version.{side}.Version", "Podman major=5", observation)

    info = engine_metadata("info")

    return validate_identity(info, uid, source) | {"version": version}


if __name__ == "__main__":
    print(json.dumps(preflight(), indent=2))
