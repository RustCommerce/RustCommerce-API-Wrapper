"""Every operation an example calls exists in the API description."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from rustcommerce._spec import Catalog, Document

ROOT = Path(__file__).parent.parent
EXAMPLES = sorted((ROOT / "examples").glob("*.py"))
#: What the client itself offers, rather than the description.
CLIENT_METHODS = {"request", "operations", "allow_writes", "whoami"}


def calls(source: str) -> set[tuple[str, ...]]:
    """The ``rc.a.b.c(...)`` chains of a program."""
    found: set[tuple[str, ...]] = set()
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        parts: list[str] = []
        target = node.func
        while isinstance(target, ast.Attribute):
            parts.append(target.attr)
            target = target.value
        if isinstance(target, ast.Name) and target.id == "rc" and parts:
            found.add(tuple(reversed(parts)))
    return found


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda path: path.name)
def test_an_example_calls_real_operations(example: Path) -> None:
    catalog = Catalog(Document.parse((ROOT / "tests/fixtures/openapi.json").read_bytes()))
    unknown = [
        ".".join(chain)
        for chain in calls(example.read_text(encoding="utf-8"))
        if chain[0] not in CLIENT_METHODS and catalog.operation(chain) is None
    ]
    assert not unknown
