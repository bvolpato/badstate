"""Notes from the person who steers. They change what `badstate next` shows, and never a verdict."""

import json
import time
from pathlib import Path
from typing import Any

from .ledger import Ledger

ACTIONS = ("prioritize", "park", "question", "note", "clear")


def notes_path(ledger: Ledger) -> Path:
    return ledger.root / "systems" / "steering.jsonl"


def read_notes(ledger: Ledger) -> list[dict[str, Any]]:
    path = notes_path(ledger)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def add_note(ledger: Ledger, ref: str, action: str, text: str = "") -> dict[str, Any]:
    if action not in ACTIONS:
        raise ValueError(f"not an action: {action!r}")
    ledger.find(ref)
    note = {"at": int(time.time()), "ref": ref, "action": action, "text": text.strip()[:2000]}
    with open(notes_path(ledger), "a") as out:
        out.write(json.dumps(note, ensure_ascii=False) + "\n")
    return note


def standing(notes: list[dict[str, Any]]) -> dict[str, str]:
    """The last priority of each claim: `prioritize` or `park`."""
    found: dict[str, str] = {}
    for note in notes:
        if note["action"] in ("prioritize", "park"):
            found[note["ref"]] = note["action"]
        elif note["action"] == "clear":
            found.pop(note["ref"], None)
    return found
