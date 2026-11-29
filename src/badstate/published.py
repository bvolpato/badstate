"""Read and verify the results repository.

results/<month>/<slug>/result.json   one result: its text, its evidence, its jobs, and its files
results/<month>/<slug>/README.md     the same for a reader
index.jsonl                          one line per result. Machine-written
systems/ and rerun/                  the ledger, and scripts that run without badstate

A result is final. It keeps the identity of each job and the digest of each file, so a later version of
badstate does not change its verdict. A new result adds files, and changes no file of another result.
"""

import json
from functools import cached_property
from pathlib import Path
from typing import Any

from .canon import sha256

FORMAT = 1
# Files that grow with later results, so no result owns them.
SHARED = ("README.md", "index.jsonl", "LICENSE", "LICENSE-TEXT.md", "rerun/TOOLS.md")


def month_of(record: dict[str, Any]) -> str:
    return record["date"][:7]


class Published:
    def __init__(self, root: Path):
        self.root = root

    @cached_property
    def results(self) -> dict[str, dict[str, Any]]:
        """The results by name, newest first."""
        paths = (self.root / "results").glob("*/*/result.json")
        found = [json.loads(path.read_text()) for path in paths]
        found.sort(key=lambda row: row["id"])
        found.sort(key=lambda row: row["date"], reverse=True)
        return {row["id"]: row for row in found}

    @property
    def exists(self) -> bool:
        return (self.root / "index.jsonl").is_file()

    @cached_property
    def jobs(self) -> dict[tuple[str, str], str]:
        """The job of each run, by `slug/claim/check` and variant. The newest result counts."""
        found: dict[tuple[str, str], str] = {}
        for row in reversed(self.results.values()):
            for check, variants in row["jobs"].items():
                found.update({(check, variant): job for variant, job in variants.items()})
        return found

    @cached_property
    def statements(self) -> dict[str, str]:
        found: dict[str, str] = {}
        for row in reversed(self.results.values()):
            found.update(row["statements"])
        return found

    def folder(self, record: dict[str, Any]) -> Path:
        return self.root / "results" / month_of(record) / record["id"]

    def index_text(self) -> str:
        """Sorted by date and name, so that a new result adds one line."""
        rows = sorted(self.results.values(), key=lambda row: (row["date"], row["id"]))
        keys = ("id", "date", "kind", "title", "headline", "claims", "digest")
        lines = [
            json.dumps({key: row[key] for key in keys}, ensure_ascii=False, sort_keys=True)
            for row in rows
        ]
        return "".join(f"{line}\n" for line in lines)

    def owners(self) -> dict[str, list[str]]:
        """The results that rest on a file."""
        found: dict[str, list[str]] = {}
        for name, row in self.results.items():
            for path in row["files"]:
                found.setdefault(path, []).append(name)
        return found

    def file_problems(self, names: set[str] | None = None) -> list[str]:
        """Files that a result names, and that are missing or different. Files that no result names."""
        problems = []
        for name, row in self.results.items():
            if names is not None and name not in names:
                continue
            for path, digest in row["files"].items():
                target = self.root / path
                if not target.is_file():
                    problems.append(f"{name}: {path} is missing")
                elif sha256(target.read_bytes()) != digest:
                    problems.append(f"{name}: {path} is not the published file")
        if names is None:
            owned = self.owners()
            for path in sorted(self.root.rglob("*")):
                place = path.relative_to(self.root).as_posix()
                if not path.is_file() or place in owned or place in SHARED:
                    continue
                free = place.startswith((".git", "brand/")) or place.endswith("/system.yaml")
                if (
                    free
                    or path.name == "result.json"
                    or (place.count("/") == 2 and path.name == "README.md")
                ):
                    continue
                problems.append(f"{place}: no result names this file")
        if (self.root / "index.jsonl").read_text() != self.index_text():
            problems.append("index.jsonl: it does not match the results")
        return problems


def verdict_problems(
    published: Published, found: dict[str, dict[str, Any]], names: set[str] | None
):
    """Does each result follow from the records next to it?"""
    problems = []
    for name, row in published.results.items():
        if names is not None and name not in names:
            continue
        for reference, evidence in row["evidence"].items():
            slug, _, claim_id = reference.partition("/")
            status = found.get(slug, {}).get(claim_id)
            if status is None:
                problems.append(f"{name}: {reference} does not exist")
                continue
            if status.verdict != evidence["verdict"]:
                problems.append(
                    f"{name}: {reference} is {status.verdict}, not {evidence['verdict']}"
                )
            for check in status.checks:
                where = f"{name}: {reference}/{check.check.id}"
                wanted = evidence["checks"][check.check.id]
                if (check.verdict, check.strength) != (wanted["verdict"], wanted["strength"]):
                    problems.append(f"{where} is {check.verdict} and {check.strength}")
                if check.confirmations < 2:
                    problems.append(f"{where} has {check.confirmations} hosts")
                if check.controls != "passed":
                    problems.append(f"{where} has controls that are {check.controls}")
                if check.review is None or check.review_stale or check.review.verdict != "faithful":
                    problems.append(f"{where} has no faithful reading")
    return problems


def win_rows(published: Published, found: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """The results in the form that the pages read."""
    rows = []
    for row in published.results.values():
        verdicts = {}
        for reference in row["claims"]:
            slug, _, claim_id = reference.partition("/")
            verdicts[reference] = found[slug][claim_id].verdict
        hidden = ("evidence", "jobs", "statements", "files", "format", "engine")
        rows.append(
            {
                **{key: value for key, value in row.items() if key not in hidden},
                "state": "published",
                "gates": [],
                "disclosure": {"status": "public", "affects": "", "note": ""},
                "verdicts": verdicts,
                "page": f"results/{month_of(row)}/{row['id']}",
            }
        )
    return rows
