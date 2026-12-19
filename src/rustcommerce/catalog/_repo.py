"""Reads a catalog kept as files, as ``rcom catalog`` does.

::

    catalog.yaml                 optional: { format: 1, on_drift: skip }
    taxonomy/*.yaml              brands, categories, labels, locations, option_types, catalogs
    products/<name>/product.yaml one product, its variants written compactly
                    description.en.md …    text a ``{ file: … }`` in product.yaml stands for
                    images/ + images.yaml  the gallery (and the variants' galleries)
                    attachments/           downloadable files

Everything read from the folder is untrusted: a path stays inside the product's own folder (no
``..``, no absolute path, no link followed), a file has a size limit, and nothing is executed.
Problems are collected, so that a check shows them all.
"""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from ..errors import UsageError
from ._canonical import canonical_json, sha256_hex
from ._yaml import parse_document

MAX_TEXT_BYTES = 1024 * 1024
MAX_IMAGE_BYTES = 6 * 1024 * 1024
MAX_ATTACHMENT_BYTES = 32 * 1024 * 1024
MAX_PRODUCT_DEPTH = 4
ON_DRIFT = ("skip", "overwrite", "ask")
IMAGE_EXTENSIONS = ("jpg", "jpeg", "png", "webp", "svg")
TAXONOMY_KEYS = ("brands", "categories", "labels", "locations", "option_types", "catalogs")
_LANGUAGE = re.compile(r"(?=[A-Za-z])[A-Za-z0-9]{1,8}(?:-[A-Za-z0-9]{1,8})*")


@dataclass(frozen=True)
class Problem:
    """Something wrong in the folder, with where."""

    path: str
    message: str

    def __str__(self) -> str:
        return f"{self.path}: {self.message}"


class CatalogError(UsageError):
    """The catalog folder cannot be pushed; ``problems`` lists everything found."""

    def __init__(self, problems: list[Problem]) -> None:
        self.problems = problems
        lines = "\n".join(f"  {problem}" for problem in problems[:50])
        super().__init__(f"{len(problems)} problem(s) in the catalog:\n{lines}")


@dataclass(frozen=True)
class Image:
    path: Path
    sha256: str
    alt: Mapping[str, str]
    decorative: bool

    def described(self) -> dict[str, Any]:
        return {"sha256": self.sha256, "alt": dict(self.alt), "decorative": self.decorative}


@dataclass(frozen=True)
class Gallery:
    """The pictures of the variants matching ``match``."""

    match: Mapping[str, str]
    mode: str
    images: tuple[Image, ...]


@dataclass(frozen=True)
class Attachment:
    path: Path
    name: str
    sha256: str


@dataclass(frozen=True)
class Product:
    folder: Path
    sku: str
    #: The document to import: ``{ file: … }`` replaced by the text, and ``media_digest`` added
    #: so that a change of media changes the fingerprint.
    document: dict[str, Any]
    images: tuple[Image, ...] = ()
    galleries: tuple[Gallery, ...] = ()
    attachments: tuple[Attachment, ...] = ()

    @property
    def has_media(self) -> bool:
        return bool(self.images or self.galleries or self.attachments)


@dataclass
class Repository:
    root: Path
    on_drift: str | None = None
    taxonomy: dict[str, list[Any]] | None = None
    products: list[Product] = field(default_factory=list)


class _Problems:
    def __init__(self) -> None:
        self.found: list[Problem] = []

    def add(self, path: Path, message: str) -> None:
        self.found.append(Problem(path.as_posix(), message))


def _is_link(path: Path) -> bool:
    """A symbolic link, or on Windows a junction or any other reparse point."""
    status = os.lstat(path)
    if stat.S_ISLNK(status.st_mode):
        return True
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return bool(getattr(status, "st_file_attributes", 0) & reparse)


def read_confined(base: Path, relative: str, limit: int) -> bytes:
    """Reads ``relative`` inside ``base``, refusing anything that could leave it."""
    if not relative or "\\" in relative or "\0" in relative:
        raise ValueError(f"'{relative}' is not a path inside the product's folder")
    parts = PurePosixPath(relative).parts
    if (
        PurePosixPath(relative).is_absolute()
        or PureWindowsPath(relative).drive
        or ".." in parts
    ):
        raise ValueError(f"'{relative}' goes outside the product's folder")
    path = base
    try:
        for part in parts:
            path = path / part
            if _is_link(path):
                raise ValueError(f"{relative}: a link is not followed")
        if not path.is_file():
            raise ValueError(f"{relative}: not a file")
        with path.open("rb") as handle:
            content = handle.read(limit + 1)
    except OSError as error:
        raise ValueError(f"{relative}: {error.strerror or error}") from error
    if len(content) > limit:
        raise ValueError(f"{relative}: more than {limit} bytes")
    return content


def read_unchanged(base: Path, path: Path, limit: int, sha256: str) -> bytes:
    """Reads ``path`` again to send it: confined as before, and still the file that was checked."""
    content = read_confined(base, path.relative_to(base).as_posix(), limit)
    if sha256_hex(content) != sha256:
        raise ValueError(f"{path.name}: changed since the folder was checked")
    return content


def _resolve_files(value: Any, base: Path, problems: _Problems, at: Path) -> Any:
    """Replaces every ``{ file: path }`` by the text of that file."""
    if isinstance(value, dict):
        if len(value) == 1 and isinstance(value.get("file"), str):
            try:
                return read_confined(base, value["file"], MAX_TEXT_BYTES).decode("utf-8")
            except UnicodeDecodeError:
                problems.add(at, f"{value['file']}: not UTF-8 text")
            except ValueError as error:
                problems.add(at, str(error))
            return value
        return {key: _resolve_files(item, base, problems, at) for key, item in value.items()}
    if isinstance(value, list):
        return [_resolve_files(item, base, problems, at) for item in value]
    return value


def _document(path: Path, problems: _Problems) -> Any:
    try:
        if _is_link(path):
            problems.add(path, "a link is not followed")
            return None
        return parse_document(path.read_bytes().decode("utf-8"))
    except (OSError, ValueError) as error:
        problems.add(path, str(error))
        return None


def _mapping(path: Path, problems: _Problems) -> dict[str, Any] | None:
    value = _document(path, problems)
    if value is None or isinstance(value, dict):
        return value
    problems.add(path, "expected a mapping")
    return None


def _extension(name: str) -> str:
    return Path(name).suffix.lstrip(".").lower()


def _files(folder: Path, extensions: tuple[str, ...]) -> list[str]:
    """Regular files of a folder, by name. YAML files are its metadata, never content."""
    names = []
    for path in folder.iterdir():
        if _is_link(path) or not path.is_file():
            continue
        if extensions:
            if _extension(path.name) not in extensions:
                continue
        elif _extension(path.name) in ("yaml", "yml") or path.name.startswith("."):
            continue
        names.append(path.name)
    return sorted(names)


def _alt(entry: Mapping[str, Any], at: Path, problems: _Problems) -> dict[str, str]:
    value = entry.get("alt")
    if value is None:
        return {}
    if isinstance(value, str):
        return {"": value}
    if not isinstance(value, dict):
        problems.add(at, "alt must be text or a mapping of language to text")
        return {}
    texts = {}
    for tag, text in value.items():
        if tag and (len(tag) > 35 or not _LANGUAGE.fullmatch(tag)):
            problems.add(at, f"alt: '{tag}' is not a language tag")
        elif not isinstance(text, str):
            problems.add(at, f"alt '{tag}' must be text")
        else:
            texts[tag] = text
    return texts


def _image(entry: Any, folder: Path, at: Path, problems: _Problems) -> Image | None:
    name = None
    if isinstance(entry, dict):
        name = entry.get("file", entry.get("ref"))
    if not isinstance(name, str):
        problems.add(at, "an image needs `file` (or `ref`)")
        return None
    if _extension(name) not in IMAGE_EXTENSIONS:
        problems.add(at, f"{name}: not a picture (jpg, png, webp or svg)")
        return None
    try:
        content = read_confined(folder, name, MAX_IMAGE_BYTES)
    except ValueError as error:
        problems.add(at, str(error))
        return None
    decorative = entry.get("decorative") is True
    alt = _alt(entry, at, problems)
    if decorative and alt:
        problems.add(at, f"{name}: a decorative image has no alt text")
    if not decorative and not alt:
        problems.add(at, f"{name}: needs an alt text (or `decorative: true`)")
    return Image(folder / name, sha256_hex(content), alt, decorative)


def _images(entries: Any, folder: Path, at: Path, problems: _Problems) -> tuple[Image, ...]:
    if not isinstance(entries, list):
        return ()
    found = (_image(entry, folder, at, problems) for entry in entries)
    return tuple(image for image in found if image)


def _gallery_folder(
    folder: Path, problems: _Problems
) -> tuple[tuple[Image, ...], tuple[Gallery, ...]]:
    images_dir = folder / "images"
    if not images_dir.is_dir() or _is_link(images_dir):
        return (), ()
    config = images_dir / "images.yaml"
    if config.is_file():
        at = config
        spec = _document(config, problems)
    else:
        # No images.yaml: every picture of the folder, by name, without text.
        at = images_dir
        spec = [{"file": name} for name in _files(images_dir, IMAGE_EXTENSIONS)]
    entries: Any = spec if isinstance(spec, list) else []
    variants: Any = []
    if isinstance(spec, dict):
        entries = spec.get("images")
        variants = spec.get("variants")
    images = _images(entries, images_dir, at, problems)
    galleries = []
    for gallery in variants if isinstance(variants, list) else []:
        if not isinstance(gallery, dict):
            gallery = {}
        match = gallery.get("match")
        if not isinstance(match, dict) or not match:
            problems.add(at, "a `variants` entry needs a non-empty `match`")
            continue
        # A value left out would widen the selection to variants that were not meant.
        wrong = [axis for axis, value in match.items() if not isinstance(value, str)]
        if wrong:
            problems.add(at, f"match: write the value of {', '.join(wrong)} as text, in quotes")
            continue
        mode = gallery.get("mode")
        if not isinstance(mode, str):
            mode = "replace"
        if mode not in ("replace", "append"):
            problems.add(at, f"mode must be replace or append, not '{mode}'")
            continue
        galleries.append(
            Gallery(match, mode, _images(gallery.get("images"), images_dir, at, problems))
        )
    return images, tuple(galleries)


def _attachments(folder: Path, problems: _Problems) -> tuple[Attachment, ...]:
    attachments_dir = folder / "attachments"
    if not attachments_dir.is_dir() or _is_link(attachments_dir):
        return ()
    found = []
    for name in _files(attachments_dir, ()):
        try:
            content = read_confined(attachments_dir, name, MAX_ATTACHMENT_BYTES)
        except ValueError as error:
            problems.add(attachments_dir, str(error))
            continue
        found.append(Attachment(attachments_dir / name, name, sha256_hex(content)))
    return tuple(found)


def _option_text(value: Any) -> str:
    """An axis value as the server names it: always text."""
    return value if isinstance(value, str) else canonical_json(value)


def _check_media(product: Product, problems: _Problems) -> None:
    """What cannot be seen from one file: the same picture twice, a selector matching nothing."""
    first: dict[str, Path] = {}
    every = [*product.images, *(i for g in product.galleries for i in g.images)]
    for image in every:
        other = first.setdefault(image.sha256, image.path)
        if other != image.path:
            problems.add(
                product.folder,
                f"{image.path.name} has the same content as {other.name}: "
                "name that one instead of keeping two copies",
            )
    for gallery in product.galleries:
        if "variants" not in product.document:
            problems.add(
                product.folder, "images.yaml has `variants` but the product has no `variants`"
            )
            break
        variants = product.document["variants"]
        axes = variants.get("axes") if isinstance(variants, dict) else None
        # Without axes (a `list`), the options are not known here: the server checks.
        if not isinstance(axes, dict) or not axes:
            continue
        for axis, value in gallery.match.items():
            values = axes.get(axis)
            if not isinstance(values, list) or value not in map(_option_text, values):
                problems.add(
                    product.folder,
                    f"images.yaml matches {axis}={value}, "
                    "which is not an axis value of the product",
                )


def _attach_modes(product: Product, problems: _Problems) -> None:
    """A gallery's ``mode`` belongs to the variants it matches: it goes as an override."""
    for gallery in product.galleries:
        variants = product.document.get("variants")
        if not isinstance(variants, dict):
            return
        overrides = variants.setdefault("overrides", [])
        if isinstance(overrides, list):
            overrides.append({"match": dict(gallery.match), "images_mode": gallery.mode})
        else:
            problems.add(product.folder, "`variants.overrides` must be a list")


def _media_digest(product: Product) -> str | None:
    if not product.has_media:
        return None
    value = {
        "images": [image.described() for image in product.images],
        "galleries": [
            {
                "match": dict(g.match),
                "mode": g.mode,
                "images": [image.described() for image in g.images],
            }
            for g in product.galleries
        ],
        "attachments": [{"name": a.name, "sha256": a.sha256} for a in product.attachments],
    }
    return sha256_hex(canonical_json(value).encode("utf-8"))


def _product(folder: Path, problems: _Problems) -> Product | None:
    file = folder / "product.yaml"
    document = _mapping(file, problems)
    if document is None:
        return None
    document = _resolve_files(document, folder, problems, file)
    sku = document.get("sku")
    if not isinstance(sku, str) or not sku:
        problems.add(file, "a product needs a `sku`")
        return None
    images, galleries = _gallery_folder(folder, problems)
    product = Product(folder, sku, document, images, galleries, _attachments(folder, problems))
    _check_media(product, problems)
    _attach_modes(product, problems)
    digest = _media_digest(product)
    if digest:
        document["media_digest"] = digest
    return product


def _product_folders(folder: Path, depth: int) -> list[Path]:
    if (folder / "product.yaml").is_file():
        return [folder]
    if depth >= MAX_PRODUCT_DEPTH or not folder.is_dir():
        return []
    children = sorted(
        (p for p in folder.iterdir() if not _is_link(p) and p.is_dir()), key=lambda p: p.name
    )
    return [found for child in children for found in _product_folders(child, depth + 1)]


def _linked(folder: Path, problems: _Problems) -> bool:
    if not os.path.lexists(folder) or not _is_link(folder):
        return False
    problems.add(folder, "a link is not followed")
    return True


def _taxonomy(root: Path, problems: _Problems) -> dict[str, list[Any]] | None:
    folder = root / "taxonomy"
    if _linked(folder, problems) or not folder.is_dir():
        return None
    merged: dict[str, list[Any]] = {}
    files = sorted(
        (
            p
            for p in folder.iterdir()
            if not _is_link(p) and p.is_file() and p.suffix in (".yaml", ".yml")
        ),
        key=lambda p: p.name,
    )
    for file in files:
        for key, value in (_mapping(file, problems) or {}).items():
            if key not in TAXONOMY_KEYS:
                expected = ", ".join(TAXONOMY_KEYS)
                problems.add(file, f"unknown key '{key}' (expected one of {expected})")
            elif not isinstance(value, list):
                problems.add(file, f"'{key}' must be a list")
            else:
                merged.setdefault(key, []).extend(value)
    return merged or None


def read(root: str | os.PathLike[str]) -> tuple[Repository, list[Problem]]:
    """Whatever could be read, and everything that is wrong."""
    path = Path(root)
    if not path.is_dir():
        raise UsageError(f"{path} is not a folder")
    problems = _Problems()
    repository = Repository(path)
    manifest = path / "catalog.yaml"
    if not any(os.path.lexists(path / n) for n in ("catalog.yaml", "taxonomy", "products")):
        problems.add(path, "not a catalog: no catalog.yaml, taxonomy/ or products/")
    if manifest.is_file():
        content = _mapping(manifest, problems) or {}
        if content.get("format") not in (None, 1):
            problems.add(manifest, f"format {content['format']} is not known to this library")
        on_drift = content.get("on_drift")
        if on_drift in ON_DRIFT:
            repository.on_drift = on_drift
        elif on_drift is not None:
            problems.add(manifest, f"on_drift is {', '.join(ON_DRIFT)}, not '{on_drift}'")
    repository.taxonomy = _taxonomy(path, problems)
    seen: set[str] = set()
    products = path / "products"
    folders = [] if _linked(products, problems) else _product_folders(products, 0)
    for folder in folders:
        product = _product(folder, problems)
        if product is None:
            continue
        if product.sku in seen:
            problems.add(folder, f"sku '{product.sku}' is used by another product")
            continue
        seen.add(product.sku)
        repository.products.append(product)
    return repository, problems.found


def load(root: str | os.PathLike[str]) -> Repository:
    """Reads a catalog folder; raises :class:`CatalogError` when anything is wrong with it."""
    repository, problems = read(root)
    if problems:
        raise CatalogError(problems)
    return repository
