#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["igraph>=0.11,<1", "numpy>=2,<3", "scipy>=1.14,<2"]
# ///
"""Draw the state space at the top of the website.

TLC writes every state of the job protocol for small bounds. This script finds the states that a run
without a fault can reach, the states that break claim BP-004, and the run that the ledger recorded
for it. Then it computes a layout in three dimensions: the distance between two points follows the
number of steps between two states. Nobody chose the shape.

    uv run web/site/state_space.py LEDGER tla2tools.jar web/site/state-space.json

The two hosts of the model are interchangeable. The layout keeps that symmetry.
"""

import base64
import json
import re
import subprocess
import sys
import tempfile
from collections import deque
from pathlib import Path

import igraph
import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import shortest_path

FLAGS = "ACK_EARLY RECORD_TWICE FORGET_RECORDED FORGET_DEAD FAIL_RUNNING LEASE_MORE ASK_ONCE DEATH_IS_A_GUESS"
SIZES = {"MaxAttempts": 2, "MaxCrashes": 1, "MaxFailures": 2, "Confirm": 2}
FAULTS = {"Die", "DieLate", "Error", "GiveUp", "Crash", "Drop"}
CONFIG = [
    "SPECIFICATION Spec",
    'CONSTANT Jobs = {"j1"}',
    'CONSTANT Hosts = {"h1", "h2"}',
    *(f"CONSTANT {name} = {value}" for name, value in SIZES.items()),
    *(f"CONSTANT {name} = FALSE" for name in FLAGS.split()),
    "INVARIANT HostsDiffer",
    "VIEW View",
    "CHECK_DEADLOCK FALSE",
]


def dump(models: Path, jar: str) -> str:
    """Let TLC visit every state, and go on after a violation."""
    with tempfile.TemporaryDirectory() as name:
        work = Path(name)
        for module in ("Protocol.tla", "Rules.tla"):
            (work / module).write_text((models / module).read_text())
        (work / "Protocol.cfg").write_text("\n".join(CONFIG) + "\n")
        java = ["java", "-cp", jar, "tlc2.TLC", "-continue", "-dump", "dot,actionlabels", "g.dot"]
        subprocess.run(
            [*java, "-workers", "1", "-config", "Protocol.cfg", "Protocol.tla"],
            cwd=work,
            capture_output=True,
        )
        return (work / "g.dot").read_text()


def is_bad(label: str) -> bool:
    """Two recorded results of the job come from one host."""
    attempts = [row for row in re.findall(r"\[job(.*?)\]", label) if "recorded" in row]
    hosts = [re.search(r'host \|-> \\"(\w+)', row).group(1) for row in attempts]
    return len(hosts) != len(set(hosts))


def bfs(start: str, after: dict[str, dict[str, set[str]]], allowed=lambda actions: True):
    depth, queue = {start: 0}, deque([start])
    while queue:
        node = queue.popleft()
        for target, actions in after.get(node, {}).items():
            if target not in depth and allowed(actions):
                depth[target] = depth[node] + 1
                queue.append(target)
    return depth


def recorded_actions(ledger: Path) -> list[str]:
    folder = ledger / "systems/badstate-protocol/attempts/BP-004"
    for path in sorted(folder.glob("*.json")):
        record = json.loads(path.read_text())
        if record["variant"] == "main" and record["outcome"]["verdict"] == "refuted":
            return [step["action"] for step in record["outcome"]["trace"]["steps"]][1:]
    raise SystemExit("the ledger has no run of BP-004")


def follow(start: str, actions: list[str], after, labels) -> list[str]:
    """The recorded run, in this graph. Both graphs come from one model with other bounds."""
    paths = [[start]]
    for action in actions:
        paths = [
            [*path, target]
            for path in paths
            for target, names in after.get(path[-1], {}).items()
            if action in names
        ]
    return min(path for path in paths if is_bad(labels[path[-1]]))


def mirror(nodes: list[str], labels: dict[str, str]) -> np.ndarray:
    """The state in which the hosts have changed places."""
    plain = [re.sub(r"/\\\\ act = .*?\\n", "", labels[node]) for node in nodes]
    number = {text: index for index, text in enumerate(plain)}
    swap = [text.replace("h1", "@").replace("h2", "h1").replace("@", "h2") for text in plain]
    return np.array([number[text] for text in swap])


def stress(points: np.ndarray, steps: np.ndarray, rounds: int, power: float) -> np.ndarray:
    """Move the points until their distances follow the numbers of steps."""
    count = len(points)
    weight = np.where(steps > 0, 1 / np.maximum(steps, 1e-9) ** power, 0)
    laplace = np.diag(weight.sum(1)) - weight
    inverse = np.linalg.pinv(laplace + np.ones((count, count)) / count) - 1 / count
    for _ in range(rounds):
        far = np.sqrt(((points[:, None] - points[None]) ** 2).sum(-1))
        pull = -weight * np.where(far > 1e-9, steps / np.maximum(far, 1e-9), 0)
        np.fill_diagonal(pull, 0)
        np.fill_diagonal(pull, -pull.sum(1))
        points = inverse @ (pull @ points)
    return points - points[0]


def layout(count: int, pairs: np.ndarray, swap: np.ndarray, left: np.ndarray, bad: np.ndarray):
    import random

    random.seed(5)
    igraph.set_random_number_generator(random)
    graph = igraph.Graph(n=count, edges=pairs.tolist())
    ones = np.ones(len(pairs))
    matrix = csr_matrix((ones, (pairs[:, 0], pairs[:, 1])), shape=(count, count))
    steps = shortest_path(matrix, directed=False, unweighted=True)
    points = np.array(graph.layout_kamada_kawai_3d(maxiter=30 * count).coords)
    points -= points[0]
    points = points @ np.linalg.svd(points - points.mean(0), full_matrices=False)[2].T
    if points[left, 0].mean() > 0:
        points[:, 0] *= -1
    right = ~left & (swap != np.arange(count))
    points[right] = points[swap[right]] * [-1, 1, 1]
    points[swap == np.arange(count), 0] = 0
    for power in (2.0, 1.2):
        points = stress(points, steps, 140, power)
    # Turn the bad states to the bottom, and make both halves exactly equal.
    middle = points[bad][:, 1:].mean(0)
    angle = np.pi - np.arctan2(middle[1], middle[0])
    turn = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])
    points[:, 1:] = points[:, 1:] @ turn.T
    points = (points + points[swap] * [-1, 1, 1]) / 2
    return points / np.abs(points).max()


def packed(values, kind: str) -> str:
    return base64.b64encode(np.asarray(values, dtype=kind).tobytes()).decode()


def main() -> None:
    ledger, jar, target = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
    text = dump(ledger / "systems/badstate-protocol/models", jar)
    labels = dict(re.findall(r'^(-?\d+) \[label="((?:[^"\\]|\\.)*)"', text, re.MULTILINE))
    start = re.search(r"^(-?\d+) \[label=.*style = filled\]", text, re.MULTILINE).group(1)
    after: dict[str, dict[str, set[str]]] = {}
    for a, b, action in re.findall(r'^(-?\d+) -> (-?\d+) \[label="(\w+)"', text, re.MULTILINE):
        if a != b:
            after.setdefault(a, {}).setdefault(b, set()).add(action)
    depth = bfs(start, after)
    free = bfs(start, after, lambda actions: bool(actions - FAULTS))
    nodes = list(depth)
    number = {node: index for index, node in enumerate(nodes)}
    bad = np.array([is_bad(labels[node]) for node in nodes])
    edges = [
        (number[a], number[b], bool(names - FAULTS)) for a in after for b, names in after[a].items()
    ]
    pairs = np.array([edge[:2] for edge in edges])
    left = np.array([re.search(r'host \|-> \\"(\w*)', labels[n]).group(1) == "h1" for n in nodes])
    points = layout(len(nodes), pairs, mirror(nodes, labels), left, bad)
    kinds = [(node in free) + 2 * int(is_bad(labels[node])) for node in nodes]
    data = {
        "states": len(nodes),
        "steps": len(edges),
        "free": len(free),
        "bad": int(bad.sum()),
        "depth": max(depth.values()),
        "path": [number[node] for node in follow(start, recorded_actions(ledger), after, labels)],
        "xyz": packed(np.round(points * 32767), "<i2"),
        "depths": packed([depth[node] for node in nodes], "u1"),
        "kinds": packed(kinds, "u1"),
        "edges": packed(pairs, "<u2"),
        "quiet": packed([edge[2] for edge in edges], "u1"),
    }
    assert not any(kind == 3 for kind in kinds), "a run without a fault reaches a bad state"
    target.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    print({key: data[key] for key in ("states", "steps", "free", "bad", "depth", "path")})


if __name__ == "__main__":
    main()
