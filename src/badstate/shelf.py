"""Several ledgers on one page. A source that a person points at has its own ledger."""

import os
import stat
from pathlib import Path
from typing import Any

from . import snapshot
from .ledger import Ledger, LedgerError
from .paths import repo_root
from .status import ClaimStatus


class ShelfError(RuntimeError):
    """The pages cannot show the current evidence. A later request can try again."""


def directory(path: Path) -> bool:
    try:
        return stat.S_ISDIR(path.stat().st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False


def find_roots(folders: list[Path]) -> list[Path]:
    """Accept each named ledger or folder of ledgers. Reject a missing or empty folder."""
    roots = []
    for folder in folders or [repo_root()]:
        folder = folder.expanduser().resolve()
        try:
            if directory(folder / "systems"):
                roots.append(folder)
                continue
            inside = sorted(folder.iterdir()) if directory(folder) else []
            matches = [path.resolve() for path in inside if directory(path / "systems")]
        except OSError as error:
            raise ShelfError(f"Cannot read {folder}: {error}") from error
        if not matches:
            raise ShelfError(f"{folder} has no ledger")
        roots.extend(matches)
    return list(dict.fromkeys(roots))


def stamp(root: Path) -> tuple:
    """Track individual files, including replacements that preserve the modification time."""
    entries = []

    def visit(folder: Path):
        # Unlike glob, scandir reports unreadable directories.
        with os.scandir(folder) as children:
            for child in children:
                if folder == root and child.name not in (
                    "systems",
                    "wins",
                    "results",
                    "index.jsonl",
                    "scope.json",
                ):
                    continue
                info = child.stat()
                entries.append(
                    (child.path, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
                )
                if stat.S_ISDIR(info.st_mode):
                    if child.is_symlink():
                        raise ShelfError(f"Cannot track a linked ledger directory: {child.path}")
                    visit(Path(child.path))

    visit(root)
    return tuple(sorted(entries))


type Page = tuple[Ledger, dict[str, dict[str, ClaimStatus]]]


class Shelf:
    """Read ledgers again only when their files change. A new ledger in a folder is found too."""

    def __init__(self, folders: list[Path]):
        self.folders = folders
        self.roots = find_roots(folders)
        self.cache: dict[Path, tuple[tuple, Page]] = {}

    def load(self, root: Path) -> Page:
        key = stamp(root)
        cached = self.cache.get(root)
        if cached and cached[0] == key:
            return cached[1]
        ledger = Ledger(root)
        for path in (root / "systems").iterdir():
            if directory(path) and path.name not in ledger.systems:
                raise ShelfError(f"{path} has no system.yaml")
        for slug, item in ledger.systems.items():
            if item.system.slug != slug:
                raise ShelfError(
                    f"{item.path}: system slug {item.system.slug!r} differs from {slug!r}"
                )
        page = ledger, snapshot.statuses(ledger)
        if key != stamp(root):
            raise ShelfError(f"{root} changed while reading the ledger. Try again.")
        self.cache[root] = key, page
        return page

    def all(self) -> list[Page]:
        """Load every requested ledger before looking up a claim or writing a note."""
        found = []
        owners = {}
        self.roots = find_roots(self.folders)
        for root in self.roots:
            try:
                ledger, statuses = self.load(root)
            except (LedgerError, OSError, ValueError, KeyError) as error:
                raise ShelfError(f"Cannot read {root}: {error}") from error
            for slug in statuses:
                if slug in owners:
                    raise ShelfError(f"duplicate system {slug!r} in {owners[slug]} and {root}")
                owners[slug] = root
            found.append((ledger, statuses))
        return found

    def find(self, slug: str, claim_id: str) -> tuple[Ledger, ClaimStatus] | None:
        for ledger, statuses in self.all():
            status = statuses.get(slug, {}).get(claim_id)
            if status is not None:
                return ledger, status
        return None

    def index(self, live: bool) -> dict[str, Any]:
        parts = []
        for ledger, found in self.all():
            try:
                part = snapshot.index(ledger, found, live)
            except (LedgerError, OSError, ValueError, KeyError) as error:
                raise ShelfError(f"Cannot read {ledger.root}: {error}") from error
            for win in part["wins"]:
                for ref in win["claims"]:
                    if ref.partition("/")[0] not in found:
                        raise ShelfError(f"{win['id']} refers to {ref!r} outside {ledger.root}")
            parts.append(part)
        joined = dict(parts[0])
        for key in ("systems", "next", "runs", "notes", "wins"):
            joined[key] = [item for part in parts for item in part[key]]
        joined["runs"].sort(key=lambda row: row["started"], reverse=True)
        joined["next"].sort(key=lambda row: row["urgency"])
        return joined
