"""The API description on disk, one copy per server and identity.

The server filters the description by the caller's permissions, so identities never share
one. The copy holds no secret.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

import platformdirs

#: A copy younger than this is used without asking the server.
FRESH_SECONDS = 24 * 3600
#: An unknown name triggers a refresh unless the copy is younger than this.
JUST_FETCHED_SECONDS = 60


@dataclass(frozen=True)
class Cached:
    spec: bytes
    etag: str | None
    fetched_at: float


class SpecCache:
    def __init__(self, base_url: str, identity: str, directory: Path | None = None) -> None:
        digest = hashlib.sha256(f"{base_url}\0{identity}".encode()).hexdigest()[:32]
        root = directory or Path(platformdirs.user_cache_dir("rustcommerce-python"))
        self.path = root / f"{digest}.json"

    def load(self) -> Cached | None:
        try:
            data = json.loads(self.path.read_bytes())
            return Cached(data["spec"].encode(), data.get("etag"), float(data["fetched_at"]))
        except (OSError, ValueError, KeyError, AttributeError, TypeError):
            return None

    def save(self, cached: Cached) -> None:
        """Written atomically; a disk that refuses only costs a download next time."""
        payload = json.dumps(
            {
                "spec": cached.spec.decode("utf-8"),
                "etag": cached.etag,
                "fetched_at": cached.fetched_at,
            }
        )
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            handle, temporary = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(payload)
            os.replace(temporary, self.path)
        except OSError:
            return
