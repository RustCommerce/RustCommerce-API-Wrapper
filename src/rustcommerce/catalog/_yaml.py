"""YAML read as ``rcom`` reads it (YAML 1.2 scalars), not as PyYAML does by default.

PyYAML follows YAML 1.1: ``no`` and ``on`` become booleans, ``2020-01-01`` a date and ``012`` an
octal number. Here they stay text. Anchors and aliases are refused, as are a key written twice
and a number that cannot be kept exactly: nothing is silently dropped or rounded.
"""

from __future__ import annotations

import json
import math
import re
from decimal import Decimal
from typing import Any

from ..errors import UsageError

try:
    import yaml
except ImportError as error:  # pragma: no cover - depends on how the package was installed
    raise UsageError(
        'catalog support needs PyYAML: pip install "rustcommerce[catalog]"'
    ) from error

MAX_DOCUMENT_BYTES = 8 * 1024 * 1024
#: As deep as serde_json reads.
MAX_DEPTH = 128
_NULL = {"", "~", "null", "Null", "NULL"}
_BOOL = {"true": True, "True": True, "TRUE": True, "false": False, "False": False, "FALSE": False}
_INTEGER = re.compile(r"[-+]?(?:0x[0-9a-fA-F]+|0o[0-7]+|0b[01]+|[1-9][0-9]*|0)")
_LEADING_ZERO = re.compile(r"[-+]?0[0-9]+")
_FLOAT = re.compile(r"[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?")
_NOT_FINITE = re.compile(r"[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN)")


def _integer(text: str, base: int = 10) -> int:
    number = int(text, base)
    if not -(2**63) <= number < 2**64:
        raise ValueError(f"number out of range: {text}")
    return number


def _decimal(text: str) -> float:
    """A float, only when its shortest writing is the number that was written."""
    value = float(text)
    if not math.isfinite(value) or Decimal(repr(value)) != Decimal(text):
        raise ValueError(f"{text} cannot be kept exactly: write it in quotes to keep it as text")
    return value


def _mapping(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    mapping: dict[str, Any] = {}
    for key, value in pairs:
        if key in mapping:
            raise ValueError(f"the key '{key}' is written twice")
        mapping[key] = value
    return mapping


def _scalar(text: str) -> Any:
    """What an unquoted scalar stands for."""
    if text in _NULL:
        return None
    if text in _BOOL:
        return _BOOL[text]
    if _INTEGER.fullmatch(text):
        return _integer(text, 0)
    if _NOT_FINITE.fullmatch(text):
        return None
    if not _LEADING_ZERO.fullmatch(text) and _FLOAT.fullmatch(text):
        return _decimal(text)
    return text


def _build(node: yaml.Node, seen: set[int]) -> Any:
    if id(node) in seen:
        raise ValueError("anchors and aliases are not accepted")
    seen.add(id(node))
    if isinstance(node, yaml.MappingNode):
        pairs = []
        for key, value in node.value:
            if not isinstance(key, yaml.ScalarNode):
                raise ValueError("a mapping key must be text")
            pairs.append((str(key.value), _build(value, seen)))
        return _mapping(pairs)
    if isinstance(node, yaml.SequenceNode):
        return [_build(item, seen) for item in node.value]
    if not isinstance(node, yaml.ScalarNode):
        raise ValueError("unexpected YAML node")
    # `style` is None for a plain scalar; a quoted or block one is always text.
    if node.style is None:
        return _scalar(str(node.value))
    return str(node.value)


def _check_depth(document: Any) -> None:
    level = [document]
    for _ in range(MAX_DEPTH + 1):
        level = [
            child
            for value in level
            if isinstance(value, dict | list)
            for child in (value.values() if isinstance(value, dict) else value)
        ]
        if not level:
            return
    raise ValueError("the document is nested too deeply")


def parse_document(text: str) -> Any:
    """The single document of ``text``; ``ValueError`` when there is none or several."""
    try:
        document = _parse(text)
    except RecursionError as error:
        raise ValueError("the document is nested too deeply") from error
    _check_depth(document)
    return document


def _parse(text: str) -> Any:
    if len(text.encode("utf-8")) > MAX_DOCUMENT_BYTES:
        raise ValueError(f"more than {MAX_DOCUMENT_BYTES} bytes")
    if text.lstrip().startswith(("{", "[")):
        try:
            return json.loads(
                text, object_pairs_hook=_mapping, parse_float=_decimal, parse_int=_integer
            )
        except json.JSONDecodeError:
            pass  # YAML in flow style
    try:
        nodes = list(yaml.compose_all(text, Loader=yaml.SafeLoader))
    except yaml.YAMLError as error:
        raise ValueError(f"invalid YAML: {error}") from error
    documents = []
    for node in nodes:
        value = _build(node, set())
        if value is not None:
            documents.append(value)
    if len(documents) != 1:
        raise ValueError("expected exactly one document")
    return documents[0]
