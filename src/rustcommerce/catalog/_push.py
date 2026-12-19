"""Sends a catalog folder to a server: reference data, then what changed, then pictures and files.

It follows ``rcom catalog push``: the server unfolds variants and keeps what was edited elsewhere;
this side only compares fingerprints, sends what differs and synchronises the media. Nothing is
ever deleted from the server, except an attachment replaced by a new version of itself.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .. import _engine
from .._http import Request, encode_segment
from ..client import Client
from ..errors import NotFound, RateLimited, RustCommerceError, UsageError
from ..types import Download
from ._canonical import canonical_json, source_hash
from ._gallery import held_from_export, plan_gallery
from ._repo import (
    MAX_ATTACHMENT_BYTES,
    MAX_IMAGE_BYTES,
    Image,
    Product,
    Repository,
    load,
    read_unchanged,
)
from ._yaml import parse_document

IMPORT_PATH = "/api/v1/products/import"
HASHES_PATH = "/api/v1/products/hashes"
TAXONOMY_PATH = "/api/v1/taxonomy/import"
BATCH_ROWS = 500
BATCH_BYTES = 4 * 1024 * 1024
HASH_PAGE = 1000
#: An import of a whole batch takes longer than an ordinary call.
TIMEOUT = 300.0
#: A push makes many calls: it waits when the server says so, this many times per call.
RATE_LIMIT_ATTEMPTS = 8
MAX_WAIT = 60.0
_MIME = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
    "svg": "image/svg+xml",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


@dataclass(frozen=True)
class Drift:
    """Something edited on the server since the catalog last wrote it."""

    kind: str
    key: str
    #: Which values differ (reference data only).
    fields: tuple[str, ...] = ()
    #: Whether the catalog changed it too (products only).
    repo_changed: bool = False


#: ``skip``, ``overwrite``, or a function answering which keys to overwrite.
OnDrift = str | Callable[[list[Drift]], Collection[str]]


@dataclass
class Plan:
    """What a push would do with the products. Nothing was sent."""

    create: list[str] = field(default_factory=list)
    update: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    drifted: list[Drift] = field(default_factory=list)
    #: Imported once and no longer in the folder. They are left on the server.
    absent: list[str] = field(default_factory=list)
    #: The server's preview of the reference data, when the folder has any.
    taxonomy: dict[str, Any] | None = None


@dataclass
class Report:
    """What a push did."""

    dry_run: bool = False
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    skipped_drift: list[dict[str, Any]] = field(default_factory=list)
    overwrote_drift: list[dict[str, Any]] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    taxonomy: dict[str, Any] | None = None
    media_added: int = 0
    media_changed: int = 0
    files_sent: int = 0
    #: SKU to reason, for the products whose pictures or files could not be sent.
    media_failed: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        """Nothing was refused. What was left alone for drift is not a failure."""
        refused = (self.taxonomy or {}).get("errors")
        return not (self.errors or self.media_failed or refused)

    @property
    def left_alone(self) -> int:
        return len(self.skipped_drift) + len((self.taxonomy or {}).get("skipped_drift") or [])

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _plain(value: Any) -> Any:
    """A decoded answer as ordinary dicts, so that a report can be written as JSON."""
    return json.loads(json.dumps(value, default=str))


class _Api:
    """The few calls a push makes, by path: their names are not needed."""

    def __init__(self, client: Client) -> None:
        self.client = client
        operations = {(o.method, o.path): o for o in client.operations()}
        missing = [
            f"{method} {path}"
            for method, path in (("POST", IMPORT_PATH), ("GET", HASHES_PATH))
            if (method, path) not in operations
        ]
        if missing:
            raise UsageError(
                f"this server or this account cannot take a catalog: no {', '.join(missing)}"
            )
        self._queries = {
            key: {param.name for param in operation.query_params}
            for key, operation in operations.items()
        }

    def accepts(self, path: str, parameter: str) -> bool:
        return parameter in self._queries.get(("POST", path), set())

    def has(self, method: str, path: str) -> bool:
        return (method, path) in self._queries

    def call(
        self,
        method: str,
        path: str,
        *,
        params: Sequence[tuple[str, str]] = (),
        document: Any = None,
        form: dict[str, str] | None = None,
        file: tuple[str, str, bytes] | None = None,
    ) -> Any:
        core = self.client._core
        core.guard(method)
        headers: dict[str, str] = {}
        content = None
        if document is not None:
            # The same bytes rcom would send; JSON is also the YAML the import reads.
            content = canonical_json(document).encode("utf-8")
            headers["content-type"] = "application/json"
        files: tuple[tuple[str, tuple[str, bytes, str]], ...] = ()
        if file:
            part, name, data = file
            suffix = name.rsplit(".", 1)[-1].lower()
            files = ((part, (name, data, _MIME.get(suffix, "application/octet-stream"))),)
            form = form or {}
        elif _engine.takes_idempotency_key(method, path):
            headers["idempotency-key"] = str(uuid.uuid4())
        request = Request(
            method,
            path,
            query=tuple(params),
            headers=headers,
            content=content,
            form=form,
            files=files,
        )
        for attempt in range(1, RATE_LIMIT_ATTEMPTS):
            try:
                return self.client._run(core.perform(request, TIMEOUT))
            except RateLimited as error:
                # Turned away before running, so even an upload is safe to send again.
                asked = error.retry_after
                wait = float(asked) if asked is not None else float(2**attempt)
                time.sleep(min(max(wait, 1.0), MAX_WAIT))
        return self.client._run(core.perform(request, TIMEOUT))


@dataclass(frozen=True)
class _Remote:
    id: str
    parent: str | None
    source_hash: str | None
    drifted: bool


def _remote(api: _Api, only: Sequence[str] = (), roots_only: bool = False) -> dict[str, _Remote]:
    """What the server holds, by SKU: the whole listing, or only the SKUs asked for."""
    held: dict[str, _Remote] = {}

    def read(params: list[tuple[str, str]]) -> Any:
        page = api.call("GET", HASHES_PATH, params=params)
        for item in page.get("items") or []:
            if isinstance(item.get("sku"), str):
                held[item["sku"]] = _Remote(
                    str(item.get("id") or ""),
                    item.get("parent_sku"),
                    item.get("source_hash"),
                    item.get("drifted") is True,
                )
        return page

    if only:
        for sku in only:
            read([("sku", sku), ("limit", "1")])
        return held
    after: str | None = None
    while True:
        params = [("limit", str(HASH_PAGE))]
        if roots_only:
            params.append(("roots_only", "true"))
        if after is not None:
            params.append(("after_sku", after))
        following = read(params).get("next_after")
        if not isinstance(following, str) or following == after:
            return held
        after = following


def _select(repository: Repository, only: Sequence[str]) -> list[Product]:
    if not only:
        return repository.products
    known = {product.sku for product in repository.products}
    unknown = [sku for sku in only if sku not in known]
    if unknown:
        raise UsageError(f"no product in the folder has the SKU {', '.join(unknown)}")
    return [product for product in repository.products if product.sku in only]


def _compare(
    api: _Api, products: Sequence[Product], only: Sequence[str]
) -> tuple[Plan, dict[str, str], dict[str, Drift]]:
    """The plan, each document's fingerprint and the drifted ones by SKU."""
    roots_only = not any(p.document.get("parent_sku") for p in products)
    remote = _remote(api, only, roots_only)
    plan, hashes, drifted = Plan(), {}, {}
    for product in products:
        sku = product.sku
        hashes[sku] = source_hash(product.document)
        held = remote.get(sku)
        if held is None:
            plan.create.append(sku)
            continue
        same = held.source_hash == hashes[sku]
        if held.drifted:
            drifted[sku] = Drift("product", sku, repo_changed=not same)
        elif same:
            plan.unchanged.append(sku)
        else:
            plan.update.append(sku)
    plan.drifted = list(drifted.values())
    if not only:
        names = {product.sku for product in products}
        plan.absent = sorted(
            sku
            for sku, held in remote.items()
            if held.source_hash and not held.parent and sku not in names
        )
    return plan, hashes, drifted


def _drift_mode(on_drift: OnDrift | None, manifest: str | None) -> OnDrift:
    mode = on_drift if on_drift is not None else manifest or "skip"
    if callable(mode) or mode in ("skip", "overwrite"):
        return mode
    if mode == "ask":
        return "skip"  # nobody to ask: left alone, never silently overwritten
    raise UsageError(f"on_drift is 'skip', 'overwrite' or a function, not {mode!r}")


def _taxonomy(
    api: _Api, document: dict[str, Any], mode: OnDrift, dry_run: bool
) -> dict[str, Any]:
    if not api.has("POST", TAXONOMY_PATH):
        raise UsageError("this server or this account cannot import reference data")

    def post(params: list[tuple[str, str]]) -> dict[str, Any]:
        answer: dict[str, Any] = _plain(
            api.call("POST", TAXONOMY_PATH, params=params, document=document)
        )
        return answer

    def send(overwrite: bool, preview: bool) -> dict[str, Any]:
        params = []
        if overwrite and api.accepts(TAXONOMY_PATH, "on_drift"):
            params.append(("on_drift", "overwrite"))
        if preview:
            # A server that cannot preview must not be sent a write instead.
            if not api.accepts(TAXONOMY_PATH, "dry_run"):
                raise UsageError("this server cannot preview reference data")
            params.append(("dry_run", "true"))
            with api.client.allow_writes():
                return post(params)
        return post(params)

    overwrite = mode == "overwrite"
    if callable(mode) and not dry_run:
        held = [
            Drift(str(r.get("kind")), str(r.get("key")), tuple(r.get("fields") or ()))
            for r in send(False, True).get("skipped_drift") or []
        ]
        # The server overwrites all reference data or none: only a yes to every one does.
        overwrite = bool(held) and {d.key for d in held} <= set(mode(held))
    return send(overwrite, dry_run)


def plan(client: Client, path: str | os.PathLike[str], *, only: Iterable[str] = ()) -> Plan:
    """What :func:`push` would do. Nothing is written."""
    repository = load(path)
    wanted = list(only)
    products = _select(repository, wanted)
    api = _Api(client)
    taxonomy = None
    if repository.taxonomy and not wanted:
        mode = _drift_mode(None, repository.on_drift)
        taxonomy = _taxonomy(api, repository.taxonomy, mode, dry_run=True)
    result, _, _ = _compare(api, products, wanted)
    result.taxonomy = taxonomy
    return result


def _batches(documents: Sequence[dict[str, Any]], rows: int) -> Iterable[list[dict[str, Any]]]:
    batch: list[dict[str, Any]] = []
    size = 0
    for document in documents:
        length = len(canonical_json(document).encode("utf-8"))
        if batch and (len(batch) >= rows or size + length > BATCH_BYTES):
            yield batch
            batch, size = [], 0
        batch.append(document)
        size += length
    if batch:
        yield batch


def _import(api: _Api, documents: list[dict[str, Any]], mode: OnDrift, report: Report,
            rows: int) -> None:
    params = []
    if report.dry_run:
        if not api.accepts(IMPORT_PATH, "dry_run"):
            raise UsageError("this server cannot preview an import")
        params.append(("dry_run", "true"))
    if api.accepts(IMPORT_PATH, "on_drift"):
        params.append(("on_drift", "overwrite" if mode == "overwrite" else "skip"))
    # Parents first: a document naming a parent needs it to exist.
    for wants_parent in (False, True):
        phase = [d for d in documents if bool(d.get("parent_sku")) == wants_parent]
        for batch in _batches(phase, rows):
            if report.dry_run:
                with api.client.allow_writes():
                    answer = _plain(
                        api.call("POST", IMPORT_PATH, params=params, document=batch)
                    )
            else:
                answer = _plain(api.call("POST", IMPORT_PATH, params=params, document=batch))
            report.created += answer.get("created") or 0
            report.updated += answer.get("updated") or 0
            report.unchanged += answer.get("unchanged") or 0
            for name in ("skipped_drift", "overwrote_drift", "errors"):
                for row in answer.get(name) or []:
                    # A row's position is its batch's: name the product instead.
                    index = row.pop("index", None)
                    if isinstance(index, int) and 0 <= index < len(batch):
                        row["sku"] = row.get("sku") or batch[index].get("sku")
                    getattr(report, name).append(row)


# -- pictures and files --------------------------------------------------------


def _text(image: Image) -> dict[str, Any]:
    return {"alt": dict(image.alt), "decorative": image.decorative}


class _Media:
    def __init__(self, api: _Api, report: Report) -> None:
        self.api = api
        self.report = report
        #: A gallery or a file list was left alone: its product was edited on the server.
        self.left = False

    def write(self, method: str, path: str, **content: Any) -> Any:
        # These changes are the catalog's, not an edit to protect.
        return self.api.call(method, path, params=(("source_sync", "true"),), **content)

    def attach(self, base: str, folder: Path, image: Image) -> str:
        try:
            answer = self.write(
                "POST", f"{base}/images/by-hash", document={**_text(image), "sha256": image.sha256}
            )
        except NotFound:
            data = read_unchanged(folder, image.path, MAX_IMAGE_BYTES, image.sha256)
            answer = self.write(
                "POST",
                f"{base}/images",
                form={"meta": canonical_json(_text(image))},
                file=("image", image.path.name, data),
            )
            self.report.files_sent += 1
        identifier = answer.get("image_id") if isinstance(answer, dict) else None
        if not isinstance(identifier, str):
            raise RustCommerceError("the server answered no image_id")
        return identifier

    def gallery(
        self, product: str, row: dict[str, Any], folder: Path, wanted: Sequence[Image]
    ) -> None:
        base = f"/api/v1/products/{encode_segment(product)}"
        changes = plan_gallery(held_from_export(row.get("images")), wanted)
        added: dict[int, str] = {}
        for index in changes.attach:
            added[index] = self.attach(base, folder, wanted[index])
            self.report.media_added += 1
        for identifier, index in changes.retext:
            path = f"{base}/images/{encode_segment(identifier)}"
            self.write("PATCH", path, document=_text(wanted[index]))
            self.report.media_changed += 1
        if changes.order is not None:
            ids = [added[s] if isinstance(s, int) else s for s in changes.order]
            self.write("PUT", f"{base}/images/order", document={"image_ids": ids})
            self.report.media_changed += 1

    def attachments(self, product: str, source: Product) -> None:
        if not source.attachments:
            return
        base = f"/api/v1/products/{encode_segment(product)}/attachments"
        held = {h.get("filename"): h for h in self.api.call("GET", base) or []}
        for wanted in source.attachments:
            data = read_unchanged(
                source.folder, wanted.path, MAX_ATTACHMENT_BYTES, wanted.sha256
            )
            found = held.get(wanted.name)
            if found is None:
                self.report.media_added += 1
            else:
                sha256 = found.get("content_sha256")
                same = sha256 == wanted.sha256 if sha256 else found.get("byte_size") == len(data)
                if same:
                    continue
                self.write("DELETE", f"{base}/{encode_segment(str(found.get('document_id')))}")
                self.report.media_changed += 1
            self.write("POST", base, file=("file", wanted.name, data))
            self.report.files_sent += 1

    def product(self, source: Product) -> None:
        held = _remote(self.api, [source.sku]).get(source.sku)
        rows = self.family(held.id) if held else []
        if held is None or not rows:
            # An error keeps the product in the pending note: the next push sends its media.
            raise RustCommerceError("not found on the server: pictures and files not sent")
        root = rows[0]
        # What was edited on the server was left alone by the import: so are its media.
        root_drifted = root.get("drifted") is True
        self.left = root_drifted
        if not root_drifted and source.images:
            self.gallery(held.id, root, source.folder, source.images)
        for gallery in source.galleries:
            for row in rows[1:]:
                options = {
                    o.get("option_type"): o.get("value") for o in row.get("variant_options") or []
                }
                if any(options.get(axis) != value for axis, value in gallery.match.items()):
                    continue
                if not isinstance(row.get("id"), str):
                    continue
                if row.get("drifted") is True:
                    self.left = True
                    continue
                self.gallery(row["id"], row, source.folder, gallery.images)
        if not root_drifted:
            self.attachments(held.id, source)

    def family(self, product: str) -> list[dict[str, Any]]:
        """The rows of a family export: the product first, then its variants."""
        answer = self.api.call("GET", f"/api/v1/products/{encode_segment(product)}/export")
        if isinstance(answer, Download):
            answer = answer.content.decode("utf-8")
        if isinstance(answer, str):
            answer = parse_document(answer)
        if isinstance(answer, dict):
            answer = [answer]
        return [row for row in answer or [] if isinstance(row, dict)]


class _Pending:
    """The products whose media a server is still owed, in ``.rcom/media-pending.json``.

    A change of media is part of a product's fingerprint: once the product is imported, only this
    note says that its pictures or files still have to be sent.
    """

    def __init__(self, root: Path, target: str) -> None:
        self.folder = root / ".rcom"
        self.file = self.folder / "media-pending.json"
        self.target = target

    def _all(self) -> dict[str, list[str]]:
        try:
            content = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return content if isinstance(content, dict) else {}

    def read(self) -> set[str]:
        return set(self._all().get(self.target) or [])

    def write(self, skus: set[str]) -> None:
        if skus == self.read():
            return
        content = self._all()
        content[self.target] = sorted(skus)
        temporary = self.folder / f"media-pending.{uuid.uuid4().hex}.tmp"
        if self.folder.is_symlink() or self.file.is_symlink():
            raise UsageError(f"{self.folder} must not be a link")
        self.folder.mkdir(exist_ok=True)
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(content, handle, indent=2)
        os.replace(temporary, self.file)


def push(
    client: Client,
    path: str | os.PathLike[str],
    *,
    on_drift: OnDrift | None = None,
    only: Iterable[str] = (),
    dry_run: bool = False,
    media: bool = True,
    resend: bool = False,
    batch: int = BATCH_ROWS,
) -> Report:
    """Sends the catalog in ``path``.

    ``on_drift`` decides what happens to what was edited on the server: ``"skip"`` (the default,
    or the folder's ``catalog.yaml``) leaves it and lists it, ``"overwrite"`` takes the folder's
    version, and a function receives the list and answers the keys to overwrite. ``only`` limits
    the push to some SKUs (and leaves the reference data alone). ``resend`` sends unchanged
    products too. A refused row does not stop the others: look at ``report.ok``.
    """
    repository = load(path)
    wanted = list(only)
    products = _select(repository, wanted)
    mode = _drift_mode(on_drift, repository.on_drift)
    api = _Api(client)
    report = Report(dry_run=dry_run)

    # The reference data first: a product names what it needs.
    if repository.taxonomy and not wanted:
        report.taxonomy = _taxonomy(api, repository.taxonomy, mode, dry_run)
        if report.taxonomy.get("errors") and not dry_run:
            return report

    comparison, hashes, drifted = _compare(api, products, wanted)
    if mode == "overwrite":
        chosen = set(drifted)
    elif callable(mode) and drifted:
        chosen = set(mode(list(drifted.values()))) & set(drifted)
    else:
        chosen = set()

    documents = []
    for product in products:
        sku = product.sku
        if sku in comparison.unchanged and not resend:
            report.unchanged += 1
        elif sku in drifted and sku not in chosen:
            report.skipped_drift.append({"sku": sku, "repo_changed": drifted[sku].repo_changed})
        else:
            document = {**product.document, "source_hash": hashes[sku]}
            if sku in chosen:
                document["on_drift"] = "overwrite"
            documents.append(document)

    pending = _Pending(repository.root, client._core.base_url)
    owed = set()
    if not dry_run:
        with_media = {p.sku for p in products if p.has_media}
        owed = pending.read() | {d["sku"] for d in documents if d["sku"] in with_media}
        # Noted before the import: a failure after it must not lose them.
        client._core.guard("POST")
        pending.write(owed)

    _import(api, documents, mode, report, max(1, batch))
    if dry_run or not media:
        return report

    refused = {row.get("sku") for row in report.errors}
    written = {d["sku"] for d in documents}
    done = set()
    for product in products:
        if product.sku in refused or product.sku not in written | owed:
            continue
        if not product.has_media:
            done.add(product.sku)
            continue
        sync = _Media(api, report)
        try:
            sync.product(product)
        except (RustCommerceError, OSError, ValueError) as error:
            report.media_failed[product.sku] = str(error)
            continue
        if not sync.left:
            done.add(product.sku)
    everything = {p.sku for p in repository.products}
    pending.write((owed - done) & everything)
    return report
