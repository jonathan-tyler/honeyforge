"""Inject write failures only into the runner's disposable volume."""

import sqlite3
import sys


def main() -> None:
    if sys.argv[1:] not in (["apply"], ["remove"]):
        raise SystemExit("Expected apply or remove")

    with sqlite3.connect("/data/attention.sqlite") as database:
        if sys.argv[1] == "apply":
            database.execute(
                "CREATE TRIGGER fail_save BEFORE INSERT ON attention_items "
                "BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END"
            )

            for table in ["attention_items", "attention_groups"]:
                database.execute(
                    f"CREATE TRIGGER fail_{table} AFTER UPDATE ON {table} "
                    "BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END"
                )
        else:
            database.execute("DROP TRIGGER fail_save")

            for table in ["attention_items", "attention_groups"]:
                database.execute(f"DROP TRIGGER fail_{table}")


if __name__ == "__main__":
    main()
