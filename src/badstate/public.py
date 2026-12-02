"""Make data public: leave out what is held back, and make times and names coarse.

A withheld run must leave no trace, so run times come only from the runs that stay. A clock time, a run
name, or an attempt name says when somebody works, so they become dates and plain numbers. A win has a
name, and its number belongs to the private ledger.
"""

import time
from typing import Any

from .canon import sha256
from .days import day_of
from .snapshot import run_row

TOLD = ("approved", "published")


def slug(title: str) -> str:
    words = "".join(letter if letter.isalnum() else " " for letter in title.lower()).split()
    return "-".join(words[:8])


def public_id(attempt_id: str) -> str:
    """An attempt ID contains its time. Its digest does not."""
    return sha256(attempt_id.encode())[:24]


def public_runs(runs: list[dict[str, Any]], only: set[str]) -> list[dict[str, Any]]:
    """Runs with only allowed attempts, with times from the start of the run."""
    found = []
    for run in runs:
        kept = [item for item in run["attempts"] if item["ref"].partition("/")[0] in only]
        if not kept:
            continue
        row = run_row(run["run_id"], kept)
        shift = day_of(row["started"]) - row["started"]
        row["attempts"] = [
            {**item, "id": public_id(item["id"]), "started": round(item["started"] + shift, 2)}
            for item in row["attempts"]
        ]
        row["started"], row["ended"] = row["started"] + shift, round(row["ended"] + shift, 2)
        found.append(row)
    for number, row in enumerate(reversed(found), start=1):
        row["run_id"] = f"run {number}"
    return found


def public_wins(wins: list[dict[str, Any]], only: set[str]) -> list[dict[str, Any]]:
    """Wins that a person approved, without numbers and without the state of the private ledger."""
    return [
        {
            **win,
            "id": slug(win["title"]),
            "state": "published",
            "gates": [],
            "disclosure": {"status": win["disclosure"]["status"], "affects": "", "note": ""},
        }
        for win in wins
        if win["state"] in TOLD
        and all(gate["passed"] for gate in win["gates"])
        and all(ref.partition("/")[0] in only for ref in win["claims"])
    ]


def public_index(index: dict[str, Any], only: set[str]) -> dict[str, Any]:
    return {
        **index,
        "generated": day_of(time.time()),
        "systems": [
            {**item, "claims": [{**claim, "assessment": None} for claim in item["claims"]]}
            for item in index["systems"]
            if item["slug"] in only
        ],
        "next": [],
        "notes": [],
        "runs": public_runs(index["runs"], only),
        "wins": public_wins(index["wins"], only),
    }


def public_claim(claim: dict[str, Any]) -> dict[str, Any]:
    """One claim page. The sandbox and the clock time of an attempt stay private."""
    claim["assessment"] = None
    for check in claim["checks"]:
        for cell in check["cells"]:
            cell["attempts"] = [
                {
                    **item,
                    "attempt_id": public_id(item["attempt_id"]),
                    "run_id": "",
                    "sandbox": "",
                    "started": day_of(item["started"]),
                }
                for item in cell["attempts"]
            ]
    return claim


def public_attempts(
    records: list[dict[str, Any]], result: str, latest: float
) -> list[dict[str, Any]]:
    """The attempts of one result. The times of a run start at zero, and come only from this result.

    No run is dated after its result, because UTC and a local date can differ.
    """
    begin: dict[str, float] = {}
    for data in records:
        run = data["run_id"]
        begin[run] = min(begin.get(run, data["started"]), data["started"])
    return [
        {
            **data,
            "attempt_id": public_id(data["attempt_id"]),
            "run_id": sha256(f"{result} {data['run_id']}".encode())[:12],
            "sandbox": "sandbox",
            "started": round(
                min(day_of(begin[data["run_id"]]), latest)
                + data["started"]
                - begin[data["run_id"]],
                2,
            ),
        }
        for data in records
    ]
