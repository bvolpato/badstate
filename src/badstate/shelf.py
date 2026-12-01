"""Several ledgers on one page. A source that a person points at has its own ledger."""

from contextlib import suppress
from pathlib import Path
from typing import Any

from . import snapshot
from .ledger import Ledger
from .paths import repo_root
from .status import ClaimStatus


def find_roots(folders: list[Path]) -> list[Path]:
    """Ledgers: the named folders, or the folders in them. Without a name, the ledger of here."""
    roots = []
    for folder in folders or [repo_root()]:
        folder = folder.expanduser().resolve()
        inside = sorted(path.parent for path in folder.glob("*/systems") if path.is_dir())
        roots += [folder] if (folder / "systems").is_dir() else inside
        if not roots:
            raise RuntimeError(f"{folder} has no ledger")
    return list(dict.fromkeys(roots))


class Shelf:
    """Read ledgers again only when their files change. A new ledger in a folder is found too."""

    def __init__(self, folders: list[Path]):
        self.folders = folders
        self.roots = find_roots(folders)
        self.cache: dict[Path, tuple[tuple, Ledger, dict[str, dict[str, ClaimStatus]]]] = {}

    def stamp(self, root: Path) -> tuple:
        newest, count = 0, 0
        for path in (root / "systems").rglob("*"):
            if path.is_file():
                newest, count = max(newest, path.stat().st_mtime_ns), count + 1
        return newest, count

    def load(self, root: Path) -> tuple[Ledger, dict[str, dict[str, ClaimStatus]]]:
        key = self.stamp(root)
        if root not in self.cache or self.cache[root][0] != key:
            ledger = Ledger(root)
            self.cache[root] = (key, ledger, snapshot.statuses(ledger))
        return self.cache[root][1:]

    def all(self) -> list[tuple[Ledger, dict[str, dict[str, ClaimStatus]]]]:
        """Each ledger that can be read. One that an agent edits now can be broken for a moment."""
        found = []
        with suppress(RuntimeError):
            self.roots = find_roots(self.folders)
        for root in self.roots:
            try:
                found.append(self.load(root))
            except Exception:
                if root in self.cache:
                    found.append(self.cache[root][1:])
        return found

    def find(self, slug: str, claim_id: str) -> tuple[Ledger, ClaimStatus] | None:
        for ledger, statuses in self.all():
            status = statuses.get(slug, {}).get(claim_id)
            if status is not None:
                return ledger, status
        return None

    def index(self, live: bool) -> dict[str, Any]:
        parts = [snapshot.index(ledger, found, live) for ledger, found in self.all()]
        if not parts:
            raise RuntimeError("no ledger can be read")
        for part in parts:
            # An old win can belong to a system with the same name in another ledger.
            names = {item["slug"] for item in part["systems"]}
            part["wins"] = [
                win
                for win in part["wins"]
                if all(ref.partition("/")[0] in names for ref in win["claims"])
            ]
        joined = dict(parts[0])
        for key in ("systems", "next", "runs", "notes", "wins"):
            joined[key] = [item for part in parts for item in part[key]]
        joined["runs"].sort(key=lambda row: row["started"], reverse=True)
        joined["next"].sort(key=lambda row: row["urgency"])
        return joined
