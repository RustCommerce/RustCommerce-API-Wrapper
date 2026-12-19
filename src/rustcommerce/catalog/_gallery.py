"""The difference between the gallery a catalog wants and the one the server holds. Pure.

It never re-sends a file the server already holds for that product, never touches a picture whose
file and text are right, and ends with at most one reordering.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from ._repo import Image


@dataclass(frozen=True)
class Held:
    """What the server holds for one picture."""

    id: str
    sha256: str | None
    alt: Mapping[str, str]
    decorative: bool


@dataclass
class GalleryPlan:
    #: Indexes in the wanted list to add.
    attach: list[int] = field(default_factory=list)
    #: Pictures whose text differs: ``(id, index in the wanted list)``.
    retext: list[tuple[str, int]] = field(default_factory=list)
    #: The order the gallery must end in, when it is not that already: held ids (``str``) and
    #: pictures still to be added (``int``, their index in the wanted list).
    order: list[str | int] | None = None


def plan_gallery(held: Sequence[Held], wanted: Sequence[Image]) -> GalleryPlan:
    """Nothing is removed: what the catalog does not list stays, after what it lists."""
    plan = GalleryPlan()
    used: set[int] = set()
    slots: list[str | int] = []
    for index, want in enumerate(wanted):
        found = next(
            (n for n, h in enumerate(held) if n not in used and h.sha256 == want.sha256), None
        )
        if found is None:
            plan.attach.append(index)
            slots.append(index)
            continue
        used.add(found)
        picture = held[found]
        if dict(picture.alt) != dict(want.alt) or picture.decorative != want.decorative:
            plan.retext.append((picture.id, index))
        slots.append(picture.id)
    slots.extend(picture.id for n, picture in enumerate(held) if n not in used)
    if slots != [h.id for h in held]:
        plan.order = slots
    return plan


def held_from_export(images: Any) -> list[Held]:
    """The held pictures of a product, from the ``images`` of an export row."""
    found = []
    for image in images if isinstance(images, list) else []:
        url = str(image.get("url") or "")
        identifier = url.removeprefix("/api/files/")
        if identifier == url or not identifier or "/" in identifier:
            continue
        sha256 = image.get("content_sha256")
        alt = image.get("alt")
        found.append(
            Held(
                identifier,
                sha256 if isinstance(sha256, str) else None,
                alt if isinstance(alt, dict) else {},
                image.get("decorative") is True,
            )
        )
    return found
