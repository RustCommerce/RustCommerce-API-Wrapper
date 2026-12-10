"""Who is calling: a robot account, or a person who approved this client."""

from __future__ import annotations

from .base import Auth
from .robot import RobotAuth, generate_key
from .session import KeyringStore, MemoryStore, SessionAuth, TokenStore

__all__ = [
    "Auth",
    "KeyringStore",
    "MemoryStore",
    "RobotAuth",
    "SessionAuth",
    "TokenStore",
    "generate_key",
]
