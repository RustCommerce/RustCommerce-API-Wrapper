"""The API description, read as data, and the operations it stands for.

Every operation that says what resource it acts on and with what verb
(``x-rcom-resource``, ``x-rcom-verb``) becomes an :class:`Operation`. Nothing here knows a
product from an invoice: a new endpoint of the platform appears with no change to this
library. The rules mirror ``rcom``'s (``crates/cli/rcom-core``).
"""

from __future__ import annotations

import json
import keyword
import re
import warnings
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from ._http import check_path
from .errors import SpecError, UsageError

MAX_SPEC_BYTES = 16 * 1024 * 1024
MAX_REF_DEPTH = 16
API_PREFIX = "/api/v1/"
#: Sign-in has its own code path, a provider's webhook is not for a client to call, and the
#: description describes itself.
EXCLUDED_RESOURCES = frozenset({"auth", "webhooks", "spec"})
#: Headers the client sets itself.
RESERVED_HEADERS = frozenset(
    {
        "authorization",
        "content-type",
        "idempotency-key",
        "user-agent",
        "x-client",
        "accept",
        "dpop",
        "cookie",
    }
)
#: Keyword arguments every call accepts, which a parameter or field cannot take.
CALL_OPTIONS = frozenset({"json_body", "idempotency_key", "timeout"})
_METHODS = ("get", "put", "post", "delete", "patch")
_KEBAB = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?$")


def python_name(text: str) -> str:
    """``list-by-id`` → ``list_by_id``; ``import`` → ``import_``."""
    name = re.sub(r"\W", "_", text.lower())
    if keyword.iskeyword(name) or name in CALL_OPTIONS:
        name += "_"
    return f"_{name}" if name[:1].isdigit() else name


@dataclass(frozen=True)
class Param:
    name: str
    python: str
    required: bool
    schema: Mapping[str, Any] = field(default_factory=dict)
    description: str = ""


@dataclass(frozen=True)
class Body:
    content_type: str
    required: bool
    #: Top-level fields; empty when the description does not pin them down.
    fields: tuple[Param, ...] = ()
    #: Whether a field outside ``fields`` is acceptable.
    open: bool = True
    schema: Mapping[str, Any] = field(default_factory=dict)

    @property
    def multipart(self) -> bool:
        return self.content_type.startswith("multipart/")


@dataclass(frozen=True)
class Lookup:
    """The read that turns a name (a SKU, a reference) into an identifier."""

    path: str
    name: str
    in_query: bool


@dataclass(frozen=True)
class Operation:
    resource: tuple[str, ...]
    verb: str
    method: str
    path: str
    path_params: tuple[Param, ...] = ()
    query_params: tuple[Param, ...] = ()
    header_params: tuple[Param, ...] = ()
    body: Body | None = None
    summary: str = ""
    description: str = ""
    response_schema: Mapping[str, Any] = field(default_factory=dict)
    permission: str | None = None
    destructive: bool = False
    deprecated: bool = False
    lookup: Lookup | None = None

    @property
    def name(self) -> str:
        return ".".join(python_name(part) for part in (*self.resource, self.verb))

    @property
    def paginated(self) -> bool:
        integers = {p.name for p in self.query_params if _type_of(p.schema) == "integer"}
        return self.method == "GET" and {"page", "per_page"} <= integers


def _type_of(schema: Mapping[str, Any]) -> str | None:
    declared = schema.get("type")
    if isinstance(declared, list):  # OpenAPI 3.1 allows ["string", "null"].
        return next((kind for kind in declared if kind != "null"), None)
    return declared if isinstance(declared, str) else None


class Document:
    """A parsed and bounded OpenAPI 3 document."""

    def __init__(self, data: Mapping[str, Any]) -> None:
        version = data.get("openapi")
        if not isinstance(version, str) or not version.startswith("3."):
            raise SpecError("the API description is not OpenAPI 3")
        paths = data.get("paths")
        if not isinstance(paths, dict):
            raise SpecError("the API description has no paths")
        for path in paths:
            try:
                check_path(path, template=True)
            except UsageError as error:
                raise SpecError(str(error)) from error
            if not path.startswith(API_PREFIX):
                raise SpecError(f"the API description names a path outside {API_PREFIX}")
        self.data = data
        self.paths: Mapping[str, Any] = paths

    @classmethod
    def parse(cls, content: bytes) -> Document:
        if len(content) > MAX_SPEC_BYTES:
            raise SpecError("the API description is too large")
        try:
            data = json.loads(content)
        except (ValueError, RecursionError) as error:
            raise SpecError("the API description is not JSON") from error
        if not isinstance(data, dict):
            raise SpecError("the API description is not an object")
        return cls(data)

    def resolve(self, node: Any) -> Mapping[str, Any]:
        """Follows ``$ref``, only inside the document's own schemas and parameters."""
        for _ in range(MAX_REF_DEPTH):
            if not isinstance(node, dict):
                return {}
            ref = node.get("$ref")
            if ref is None:
                return node
            match = re.fullmatch(r"#/components/(schemas|parameters)/([\w.\-]+)", str(ref))
            if not match:
                raise SpecError("the API description references something outside itself")
            node = self.data.get("components", {}).get(match[1], {}).get(match[2])
        raise SpecError("the API description nests references too deeply")

    def operations(self) -> Iterator[tuple[str, str, Mapping[str, Any], Mapping[str, Any]]]:
        for path in sorted(self.paths):
            item = self.paths[path]
            for method in _METHODS:
                operation = item.get(method)
                if isinstance(operation, dict):
                    yield path, method.upper(), operation, item


def _param(document: Document, raw: Mapping[str, Any], python: str, required: bool) -> Param:
    return Param(
        name=str(raw["name"]),
        python=python,
        required=required or raw.get("required") is True,
        schema=document.resolve(raw.get("schema", {})),
        description=str(raw.get("description") or ""),
    )


def _object_fields(
    document: Document, schema: Mapping[str, Any], depth: int = 0
) -> tuple[dict[str, Any], set[str]]:
    properties: dict[str, Any] = dict(schema.get("properties") or {})
    required: set[str] = set(schema.get("required") or ())
    if depth < MAX_REF_DEPTH:
        for part in schema.get("allOf") or ():
            more, needed = _object_fields(document, document.resolve(part), depth + 1)
            properties.update(more)
            required |= needed
    return properties, required


def _body(document: Document, raw: Any) -> Body | None:
    if not isinstance(raw, dict):
        return None
    content = raw.get("content")
    if not isinstance(content, dict) or not content:
        return None
    preferred = ("application/json", "application/yaml", "text/plain")
    content_type = next((kind for kind in preferred if kind in content), next(iter(content)))
    schema = document.resolve(content[content_type].get("schema", {}))
    properties, required = _object_fields(document, schema)
    fields = []
    for name, node in properties.items():
        resolved = document.resolve(node)
        fields.append(
            Param(
                name=name,
                python=python_name(name),
                required=name in required,
                schema=node if isinstance(node, dict) else {},
                description=str(resolved.get("description") or ""),
            )
        )
    open_ = (
        not fields
        or bool(schema.get("additionalProperties"))
        or any(key in schema for key in ("oneOf", "anyOf"))
    )
    return Body(content_type, raw.get("required") is True, tuple(fields), open_, schema)


def _response_schema(document: Document, responses: Any) -> Mapping[str, Any]:
    if isinstance(responses, dict):
        for status in sorted(responses):
            if str(status).startswith("2"):
                content = responses[status].get("content", {})
                schema = content.get("application/json", {}).get("schema")
                if isinstance(schema, dict):
                    return schema
    return {}


def _operation(
    document: Document,
    path: str,
    method: str,
    raw: Mapping[str, Any],
    item: Mapping[str, Any],
) -> Operation | None:
    resource_hint, verb = raw.get("x-rcom-resource"), raw.get("x-rcom-verb")
    if not isinstance(resource_hint, str) or not isinstance(verb, str):
        return None
    resource = tuple(resource_hint.split("/"))
    if not all(_KEBAB.match(part) for part in (*resource, verb)):
        return None
    if resource[0] in EXCLUDED_RESOURCES:
        return None

    declared: dict[tuple[str, str], Mapping[str, Any]] = {}
    for entry in (*item.get("parameters", ()), *raw.get("parameters", ())):
        parameter = document.resolve(entry)
        declared[(str(parameter.get("in")), str(parameter.get("name")))] = parameter

    path_params = tuple(
        _param(
            document,
            declared.get(("path", name), {"name": name, "schema": {"type": "string"}}),
            python_name(name),
            required=True,
        )
        for name in re.findall(r"\{([^}]*)\}", path)
    )
    taken = {param.python for param in path_params}
    others: dict[str, list[Param]] = {"query": [], "header": []}
    for (location, name), parameter in declared.items():
        if location not in others or (location == "header" and name.lower() in RESERVED_HEADERS):
            continue
        python = python_name(name)
        if python in taken:
            python = f"{location}_{python}"
        taken.add(python)
        others[location].append(_param(document, parameter, python, required=False))

    summary = str(raw.get("summary") or "").strip()
    description = str(raw.get("description") or "").strip()
    return Operation(
        resource=resource,
        verb=verb,
        method=method,
        path=path,
        path_params=path_params,
        query_params=tuple(others["query"]),
        header_params=tuple(others["header"]),
        body=_body(document, raw.get("requestBody")),
        summary=summary or description.partition("\n")[0],
        description=description,
        response_schema=_response_schema(document, raw.get("responses")),
        permission=raw.get("x-rcom-permission"),
        destructive=raw.get("x-rcom-destructive") is True,
        deprecated=raw.get("deprecated") is True,
    )


def _unambiguous(operations: list[Operation]) -> list[Operation]:
    """Leaves out every name two operations claim: a call must never reach the wrong route.

    The server publishes unique names, so this only guards against a faulty description.
    """
    claims = Counter(operation.name for operation in operations)
    doubled = sorted(name for name, count in claims.items() if count > 1)
    if doubled:
        warnings.warn(
            f"the API description names several routes alike, left out: {', '.join(doubled)}",
            stacklevel=2,
        )
    return [operation for operation in operations if claims[operation.name] == 1]


def _lookups(document: Document) -> dict[str, Lookup]:
    found: dict[str, Lookup] = {}
    for path, method, raw, item in document.operations():
        targets = raw.get("x-rcom-lookup")
        if method != "GET" or not isinstance(targets, list):
            continue
        read = _operation(document, path, method, raw, item)
        if read is None:
            continue
        required = [p for p in read.query_params if p.required]
        if len(read.path_params) == 1 and not required:
            lookup = Lookup(path, read.path_params[0].name, in_query=False)
        elif not read.path_params and len(required) == 1:
            lookup = Lookup(path, required[0].name, in_query=True)
        else:
            continue
        found.update({str(target): lookup for target in targets})
    return found


@dataclass
class Node:
    """A resource: its verbs and the resources inside it, by Python name."""

    operations: dict[str, Operation] = field(default_factory=dict)
    children: dict[str, Node] = field(default_factory=dict)

    def names(self) -> list[str]:
        return sorted({*self.operations, *self.children})


class Catalog:
    """Every operation of a description, as a tree."""

    def __init__(self, document: Document) -> None:
        self.document = document
        built = [
            operation
            for path, method, raw, item in document.operations()
            if (operation := _operation(document, path, method, raw, item)) is not None
        ]
        lookups = _lookups(document)
        self.operations: list[Operation] = []
        self.root = Node()
        for operation in _unambiguous(built):
            start = operation.path.find("{")
            lookup = lookups.get(operation.path[:start] + "{}") if start >= 0 else None
            if lookup and lookup.path != operation.path:
                operation = replace(operation, lookup=lookup)
            self.operations.append(operation)
            node = self.root
            for part in operation.resource:
                node = node.children.setdefault(python_name(part), Node())
            node.operations[python_name(operation.verb)] = operation
        self.operations.sort(key=lambda o: o.name)

    def node(self, parts: tuple[str, ...]) -> Node | None:
        node = self.root
        for part in parts:
            found = node.children.get(part)
            if found is None:
                return None
            node = found
        return node

    def operation(self, parts: tuple[str, ...]) -> Operation | None:
        parent = self.node(parts[:-1]) if parts else None
        return parent.operations.get(parts[-1]) if parent else None
