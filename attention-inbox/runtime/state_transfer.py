"""Portable stopped-service SQLite backup and empty-directory restore."""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path


def transfer(source: Path, destination: Path) -> None:
    if (
        source.is_symlink()
        or not source.is_file()
        or destination.is_symlink()
        or not destination.is_dir()
    ):
        raise ValueError("invalid_location")

    if any(destination.iterdir()):
        raise ValueError("destination_not_empty")

    target = destination / "attention.sqlite"
    owned = False

    try:
        # Exclusive creation never replaces an existing file, even after the directory check.
        with target.open("xb"):
            owned = True

        with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as reader:
            with closing(sqlite3.connect(target)) as writer:
                reader.backup(writer)

                if writer.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise ValueError("invalid_database")
    except BaseException:
        if owned:
            target.unlink()

        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["backup", "restore"])
    parser.add_argument("--source-db", type=Path, required=True)
    parser.add_argument("--destination-dir", type=Path, required=True)
    parser.add_argument("--service-stopped", action="store_true", required=True)
    args = parser.parse_args()

    try:
        transfer(args.source_db, args.destination_dir)
    except (ValueError, OSError, sqlite3.Error) as error:
        code = str(error) if isinstance(error, ValueError) else "storage_unavailable"

        print(json.dumps({"error": code}))
        raise SystemExit(1) from None

    print(json.dumps({"result": args.operation + "_complete"}))


if __name__ == "__main__":
    main()
