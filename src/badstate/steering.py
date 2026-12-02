"""Steering changes which claims get attention. It never changes a verdict."""

import json
import time
from pathlib import Path
from typing import Any

from .ledger import Ledger, exclusive_edit

ACTIONS = ("prioritize", "park", "question", "note", "clear")


def notes_path(ledger: Ledger) -> Path:
    return ledger.root / "systems" / "steering.jsonl"


def read_notes(ledger: Ledger) -> list[dict[str, Any]]:
    path = notes_path(ledger)
    if not path.exists():
        return []
    notes = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    for note in notes:
        if "/" not in note["ref"]:
            try:
                system, claim = ledger.find(note["ref"])
            except KeyError:
                continue
            note["ref"] = f"{system.slug}/{claim.id}"
    return notes


def add_note(ledger: Ledger, ref: str, action: str, text: str = "") -> dict[str, Any]:
    if action not in ACTIONS:
        raise ValueError(f"not an action: {action!r}")
    system, claim = ledger.find(ref)
    ref = f"{system.slug}/{claim.id}"
    note = {"at": int(time.time()), "ref": ref, "action": action, "text": text.strip()[:2000]}
    with exclusive_edit(ledger.root), open(notes_path(ledger), "a") as out:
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


def parked(ledger: Ledger) -> set[str]:
    if ledger.published:
        return set()
    return {ref for ref, action in standing(read_notes(ledger)).items() if action == "park"}
