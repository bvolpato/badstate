"""Join the states of a TLC graph that have the same values of some variables, and print JSON.

It runs in a job, so it uses only the standard library. Usage: project.py GRAPH VARIABLE...
"""

import json
import re
import sys

NODE = re.compile(r'^(-?\d+) \[label="((?:[^"\\]|\\.)*)"(.*)\];?$')
EDGE = re.compile(r'^(-?\d+) -> (-?\d+)(?: \[label="((?:[^"\\]|\\.)*)")?')


def values(label):
    """The variables of one state. A value can have more than one line."""
    text = label.replace("\\n", "\n").replace('\\"', '"').replace("\\\\", "\\")
    found, name = {}, None
    for line in text.split("\n"):
        start = re.match(r"^(?:/\\ )?([A-Za-z_]\w*) = (.*)$", line)
        if start:
            name = start.group(1)
            found[name] = start.group(2)
        elif name:
            found[name] += " " + line.strip()
    return found


def project(lines, names):
    nodes, group, edges, total, moves = {}, {}, {}, 0, 0
    waiting = []
    for line in lines:
        line = line.rstrip("\n")
        edge = EDGE.match(line)
        if edge:
            waiting.append(edge.groups())
            continue
        node = NODE.match(line)
        if not node or node.group(1) in group:
            continue
        state = values(node.group(2))
        if not all(name in state for name in names):
            continue
        key = tuple(state[name] for name in names)
        row = nodes.setdefault(key, {"states": 0, "start": False})
        row["states"] += 1
        row["start"] = row["start"] or "filled" in node.group(3)
        group[node.group(1)] = key
        total += 1
    order = {key: f"n{number}" for number, key in enumerate(nodes)}
    for start, end, action in waiting:
        if start not in group or end not in group:
            continue
        moves += 1
        key = (order[group[start]], order[group[end]])
        counts = edges.setdefault(key, {})
        counts[action or ""] = counts.get(action or "", 0) + 1
    return {
        "states": total,
        "moves": moves,
        "nodes": [
            {"id": order[key], "values": dict(zip(names, key, strict=False)), **row}
            for key, row in nodes.items()
        ],
        "edges": [
            {"from": start, "to": end, "actions": counts} for (start, end), counts in edges.items()
        ],
    }


if __name__ == "__main__":
    with open(sys.argv[1]) as graph:
        print("CHART " + json.dumps(project(graph, sys.argv[2:])))
