"""A local store of blobs by digest."""

import os
import tempfile
from pathlib import Path

from .canon import sha256
from .paths import data_dir


class BlobStore:
    def __init__(self, root: Path | None = None):
        self.root = root or data_dir() / "blobs"
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, sha: str) -> Path:
        return self.root / sha[:2] / sha

    def named(self, key: str) -> str:
        """The blob that an earlier call made for a key, if it is still here."""
        path = self.root / "named" / key
        sha = path.read_text() if path.is_file() else ""
        return sha if sha and self.has(sha) else ""

    def name(self, key: str, sha: str) -> None:
        """Remember what is slow to make, such as an archive of a large source."""
        path = self.root / "named" / key
        path.parent.mkdir(exist_ok=True)
        part = path.with_suffix(f".{os.getpid()}")
        part.write_text(sha)
        os.replace(part, path)

    def has(self, sha: str) -> bool:
        return self.path(sha).exists()

    def put(self, data: bytes) -> str:
        sha = sha256(data)
        target = self.path(sha)
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            handle, tmp = tempfile.mkstemp(dir=target.parent)
            with os.fdopen(handle, "wb") as out:
                out.write(data)
            os.replace(tmp, target)
        return sha

    def get(self, sha: str) -> bytes:
        return self.path(sha).read_bytes()
