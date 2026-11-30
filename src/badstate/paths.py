"""Locations on this machine. Nothing under these paths belongs in a public repository."""

import os
from pathlib import Path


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


def state_dir() -> Path:
    """The job queue and the event log."""
    return _base("XDG_STATE_HOME", ".local/state")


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


def bundled_examples() -> Path:
    return Path(__file__).resolve().parents[2] / "examples"


def checkout() -> Path:
    """The Git checkout of the current directory."""
    for parent in [Path.cwd(), *Path.cwd().parents]:
        if (parent / ".git").exists():
            return parent
    return Path.cwd()
