"""Locations on this machine. Nothing under these paths belongs in a public repository."""

import os
from pathlib import Path

from .canon import sha256


def _base(variable: str, default: str) -> Path:
    path = Path(os.environ.get(variable) or Path.home() / default) / "badstate"
    path.mkdir(parents=True, exist_ok=True)
    return path


def config_dir() -> Path:
    """Private configuration: hosts and privacy patterns."""
    return _base("XDG_CONFIG_HOME", ".config")


def data_dir() -> Path:
    """Content-addressed blobs and the local worker."""
    return _base("XDG_DATA_HOME", ".local/share")


def state_dir(ledger_root: Path | None = None) -> Path:
    """The job queue and the event log of one ledger. Two ledgers can run at the same time."""
    name = sha256(str(ledger_root.resolve() if ledger_root else repo_root()).encode())[:16]
    path = _base("XDG_STATE_HOME", ".local/state") / "ledgers" / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def repo_root() -> Path:
    """The ledger: the nearest directory with `systems/`. `BADSTATE_LEDGER` selects another one.

    Without a ledger, the examples are used.
    """
    chosen = os.environ.get("BADSTATE_LEDGER")
    if chosen:
        return Path(chosen).expanduser().resolve()
    for parent in [Path.cwd(), *Path.cwd().parents]:
        if (parent / "systems").is_dir():
            return parent
    return bundled_examples()


def use_ledger(root: Path) -> None:
    """Make this the ledger of this process."""
    os.environ["BADSTATE_LEDGER"] = str(root)


def bundled_examples() -> Path:
    return Path(__file__).resolve().parents[2] / "examples"


def checkout() -> Path:
    """The Git checkout of the current directory."""
    for parent in [Path.cwd(), *Path.cwd().parents]:
        if (parent / ".git").exists():
            return parent
    return Path.cwd()
