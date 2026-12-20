"""The only things the engine cannot do itself.

All the logic (signing, retries, renewal, paging) is written once, as generators that
*ask* for I/O. ``Client`` and ``AsyncClient`` differ only in how they answer.
"""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import dataclass
from typing import Any, TypeVar

from ._http import Request

T = TypeVar("T")


@dataclass(frozen=True)
class Send:
    """Answered with a ``Response``; a ``TransportError`` is thrown into the flow."""

    request: Request
    timeout: float | None = None


@dataclass(frozen=True)
class Sleep:
    seconds: float


@dataclass(frozen=True)
class Locked:
    """Runs a sub-flow while holding the client's credential lock."""

    flow: Flow[Any]


Effect = Send | Sleep | Locked
Flow = Generator[Effect, Any, T]
