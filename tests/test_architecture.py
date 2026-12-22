# SPDX-License-Identifier: AGPL-3.0-or-later
"""Enforces the structure rules of docs/specification.md, section 15.3."""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "src" / "gossnab"
MODULES = sorted(ROOT.rglob("*.py"))
IDS = [str(path.relative_to(ROOT)) for path in MODULES]
MAX_LINES = 500
VAGUE_NAMES = {"base", "common", "core", "helpers", "lib", "misc", "shared", "utils"}

# A package may import itself and packages in earlier rows (STR-4).
LAYERS = [
    {"catalog"},
    {"config"},
    {"sources"},
    {"additions", "codex"},
    {"assembly"},
    {"net"},
    {"cpa", "storage"},
    {"service"},
    {"web"},
    {"cli"},
]
RANK = {package: rank for rank, layer in enumerate(LAYERS) for package in layer}
PURE = {"catalog", "sources", "additions", "codex", "assembly"}
IO_MODULES = {
    "aiohttp",
    "asyncio",
    "glob",
    "granian",
    "http",
    "litestar",
    "os",
    "random",
    "secrets",
    "shutil",
    "socket",
    "sqlite3",
    "ssl",
    "subprocess",
    "tempfile",
    "time",
    "urllib.request",
}
FRAMEWORK_OWNER = {"litestar": "web", "granian": "cli", "aiohttp": "net"}


def package_of(path: Path) -> str:
    parts = path.relative_to(ROOT).parts
    return parts[0] if len(parts) > 1 else ""


def imports_of(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{path}: use absolute imports"
            module = node.module or ""
            found.update(f"{module}.{alias.name}" for alias in node.names)
    return found


def is_within(name: str, module: str) -> bool:
    return name == module or name.startswith(f"{module}.")


def forbidden_io(path: Path) -> set[str]:
    """Return the modules this file may not import because its package does no I/O."""
    package = package_of(path)
    if package in PURE:
        return IO_MODULES | {"pathlib"}
    # Settings hold paths; only load.py may use them.
    return IO_MODULES if package == "config" and path.name != "load.py" else set()


@pytest.mark.parametrize("path", MODULES, ids=IDS)
def test_module_follows_the_structure(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    parts = path.relative_to(ROOT).parts
    package = package_of(path)
    body = ast.parse(text).body

    assert ast.get_docstring(ast.parse(text)), "STR-1: state the module's one responsibility"
    assert not VAGUE_NAMES & {part.removesuffix(".py") for part in parts}, "STR-2: vague name"
    assert len(text.splitlines()) <= MAX_LINES, "STR-3: split this module by responsibility"
    assert len(parts) <= 2, "STR-5: packages are one level deep"
    if path.name == "__init__.py":
        assert len(body) == 1, "STR-6: __init__.py holds only a docstring"
    if len(parts) == 1:
        assert path.name in {"__init__.py", "__main__.py"}, "STR-5: put it in a package"
    else:
        assert package in RANK, f"STR-4: give package {package!r} a place in LAYERS"

    # __main__.py is the entry point and may import any package, but no framework.
    rank = RANK.get(package, len(LAYERS))
    for name in imports_of(path):
        top, _, rest = name.partition(".")
        if top == "gossnab":
            target = rest.split(".")[0]
            assert target in RANK, f"STR-4: import {name} from the module that defines it"
            allowed = target == package or RANK[target] < rank
            assert allowed, f"STR-4: {package} must not import {target}"
            if package in PURE and target == "config":
                assert is_within(rest, "config.settings"), "STR-4: only the settings types"
        assert FRAMEWORK_OWNER.get(top, package) == package, f"STR-7: {top} outside its package"
        for module in forbidden_io(path):
            # `import urllib` gives access to urllib.request too.
            reaches = is_within(name, module) or is_within(module, name)
            assert not reaches, f"STR-4: no I/O in this module ({module})"
