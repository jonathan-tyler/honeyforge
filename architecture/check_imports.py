"""Authoritative static import policy, including nonexecuting type-only imports."""

import ast
import sys
from pathlib import Path

APPLICATION = "honeyforge"
COMPONENTS = f"{APPLICATION}.components."
INBOX = f"{COMPONENTS}attention_inbox"
ASSIGNMENTS = f"{COMPONENTS}assignments"
EXECUTIONS = f"{COMPONENTS}executions"
SQLITE_OWNERS = (
    f"{INBOX}._infrastructure",
    f"{INBOX}.tests",
    f"{ASSIGNMENTS}._infrastructure",
    f"{EXECUTIONS}._infrastructure",
)
FACTORY_CONSUMERS = {
    f"{INBOX}.attention_inbox_component_factories": {
        f"{APPLICATION}.composition",
        f"{INBOX}.tests.conftest",
        f"{INBOX}.tests.test_construction",
    },
    f"{ASSIGNMENTS}.assignments_component_factories": {f"{APPLICATION}.dispatch.composition"},
    f"{EXECUTIONS}.executions_component_factories": {f"{APPLICATION}.dispatch.composition"},
}
DISPATCH_CORE_LIBRARIES = {"base64", "hashlib", "hmac", "pydantic", "secrets", "time"}
CORE_LIBRARIES = {
    "__future__",
    "collections",
    "dataclasses",
    "datetime",
    "decimal",
    "enum",
    "json",
    "math",
    "re",
    "typing",
    "unicodedata",
    "uuid",
}


def component(module: str) -> str | None:
    if module.startswith(COMPONENTS):
        return COMPONENTS + module.removeprefix(COMPONENTS).split(".")[0]

    return None


def module_name(path: Path, source_root: Path) -> str:
    parts = path.relative_to(source_root).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def check(source_root: Path, consumer_roots: tuple[Path, ...] = ()) -> list[str]:
    modules = {module_name(p, source_root): p for p in source_root.rglob("*.py")}

    for root in consumer_roots:
        for path in root.rglob("*.py"):
            modules["consumers." + root.name + "." + module_name(path, root)] = path

    graph: dict[str, set[str]] = {name: set() for name in modules}
    errors: list[str] = []

    for name, path in modules.items():
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except SyntaxError:
            errors.append(f"{name}: syntax error")
            continue

        for node in ast.walk(tree):
            targets: set[str] = set()
            line = node.lineno if isinstance(node, (ast.Import, ast.ImportFrom, ast.Call)) else 0

            if isinstance(node, ast.Import):
                targets.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""

                if node.level:
                    package = (
                        name.split(".") if path.name == "__init__.py" else name.split(".")[:-1]
                    )

                    if node.level > len(package):
                        errors.append(f"{name}:{node.lineno}: escaping relative import")
                        continue

                    base = ".".join(
                        package[: len(package) - node.level + 1] + ([base] if base else [])
                    )

                targets.add(base)

                for alias in node.names:
                    candidate = f"{base}.{alias.name}"

                    if candidate in modules:
                        targets.add(candidate)

                    if alias.name == "*":
                        errors.append(f"{name}:{node.lineno}: wildcard imports are not supported")

            for target in targets:
                owner = component(name)
                target_owner = component(target)
                violation = None

                factory_consumers = FACTORY_CONSUMERS.get(target)

                if factory_consumers is not None:
                    if name not in factory_consumers:
                        violation = "restricted component factory"
                elif target_owner and target != target_owner and owner != target_owner:
                    violation = "consumer deep import"
                elif (
                    owner
                    and target_owner
                    and owner != target_owner
                    and {ASSIGNMENTS, EXECUTIONS}.intersection((owner, target_owner))
                    and (owner, target_owner) != (ASSIGNMENTS, EXECUTIONS)
                ):
                    violation = "forbidden Dispatch component dependency"

                if (
                    owner
                    and (target == APPLICATION or target.startswith(f"{APPLICATION}."))
                    and not target.startswith(COMPONENTS)
                ):
                    violation = "component-to-host edge"

                if owner and "._core" in name and violation is None:
                    library = target.split(".", 1)[0]
                    allowed_library = library in CORE_LIBRARIES or (
                        owner in (ASSIGNMENTS, EXECUTIONS) and library in DISPATCH_CORE_LIBRARIES
                    )

                    if (
                        "._infrastructure" in target
                        or factory_consumers is not None
                        or not (allowed_library or target_owner)
                    ):
                        violation = "core-to-infrastructure/framework edge"

                if owner and "._infrastructure" in name and factory_consumers is not None:
                    violation = "adapter-to-factory edge"

                if (
                    violation is None
                    and (name == APPLICATION or name.startswith(f"{APPLICATION}."))
                    and target.split(".", 1)[0] in {"sqlite3", "_sqlite3"}
                    and not any(
                        name == root or name.startswith(f"{root}.") for root in SQLITE_OWNERS
                    )
                ):
                    violation = "SQLite belongs to component infrastructure"

                if target.split(".", 1)[0] in {"importlib", "builtins"}:
                    violation = "dynamic import mechanisms are not supported"

                if violation:
                    errors.append(f"{name}:{line}: {violation}: {target}")

                if target in modules:
                    graph[name].add(target)

            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id in {"__import__", "eval", "exec"}:
                    errors.append(f"{name}:{node.lineno}: dynamic code is not supported")

    # Component-level cycles matter even when distinct internal modules do not form a cycle.
    for name, targets in tuple(graph.items()):
        owner = component(name)

        if owner:
            graph.setdefault(owner, set())

            for target in targets.copy():
                target_owner = component(target)

                if target_owner and target_owner != owner:
                    graph[owner].add(target_owner)
                    graph.setdefault(target_owner, set())

    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(name: str) -> None:
        if name in visiting:
            errors.append(f"{name}: import cycle")
            return

        if name in visited:
            return

        visiting.add(name)

        for target in sorted(graph[name]):
            visit(target)

        visiting.remove(name)
        visited.add(name)

    for name in sorted(graph):
        visit(name)

    return errors


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    errors = check(root / "src", (root / "tests", root / "deployment/attention-inbox/runtime"))

    for error in errors:
        print(error, file=sys.stderr)

    if errors:
        raise SystemExit(1)

    print("Import policy passed")


if __name__ == "__main__":
    main()
