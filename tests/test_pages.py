"""What the pages show: charts of states, several ledgers, and one file without a server."""

import json
import os
import subprocess
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from badstate import charts, hosts, onefile, server, snapshot
from badstate.blobs import BlobStore
from badstate.engines import ENGINES, Cell, Context
from badstate.engines.harness import reported
from badstate.ledger import LedgerError, SystemDir
from badstate.paths import state_dir
from badstate.records import Attempt, Chart, Check, Trace, TraceStep
from badstate.shelf import Shelf, find_roots
from badstate.worker.project import project

GRAPH = r"""strict digraph DiskGraph {
1 [label="/\\ pc = \"start\"\n/\\ n = 0\n/\\ map = (a :> 1 @@\n  b :> 2)",style = filled]
1 -> 2 [label="Take",color="black",fontcolor="black"];
2 [label="/\\ pc = \"mid\"\n/\\ n = 1\n/\\ map = (a :> 1 @@\n  b :> 2)"]
1 -> 3 [label="Take",color="black",fontcolor="black"];
3 [label="/\\ pc = \"mid\"\n/\\ n = 2\n/\\ map = (a :> 1 @@\n  b :> 2)"]
3 -> 1 [label="Reset",color="black",fontcolor="black"];
}""".replace("\\\\", "\\")


@pytest.fixture
def home(tmp_path, monkeypatch):
    for name in ("DATA", "CONFIG", "STATE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name))
    monkeypatch.delenv("BADSTATE_LEDGER", raising=False)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def make(root, slug, claim="X-001", statement="It holds."):
    base = root / "systems" / slug
    (base / "claims").mkdir(parents=True)
    (base / "system.yaml").write_text(f"slug: {slug}\ntitle: {slug}\nkind: toy\nsummary: s\n")
    (base / "claims" / f"{claim}.yaml").write_text(
        f"id: {claim}\ntitle: t\nstatement: {statement}\nkind: invariant\norigin: implied\nchecks: []\n"
    )
    return root


def test_states_with_equal_values_become_one_node():
    graph = project(GRAPH.splitlines(), ["pc"])
    assert (graph["states"], graph["moves"]) == (3, 3)
    values = {
        node["id"]: (node["values"]["pc"], node["states"], node["start"]) for node in graph["nodes"]
    }
    assert values == {"n0": ('"start"', 1, True), "n1": ('"mid"', 2, False)}
    edges = {(edge["from"], edge["to"]): edge["actions"] for edge in graph["edges"]}
    assert edges == {("n0", "n1"): {"Take": 2}, ("n1", "n0"): {"Reset": 1}}


def test_a_value_on_two_lines_is_one_value():
    graph = project(GRAPH.splitlines(), ["map"])
    assert [node["values"]["map"] for node in graph["nodes"]] == ["(a :> 1 @@ b :> 2)"]


def test_an_unknown_variable_gives_no_node():
    assert project(GRAPH.splitlines(), ["nothing"])["nodes"] == []


def test_the_counterexample_is_a_path_of_the_chart():
    graph = project(GRAPH.splitlines(), ["pc", "map"])
    state = {"map": {"a": 1, "b": 2}}
    steps = [
        TraceStep(index=1, action="Init", state={"pc": "start", **state}),
        TraceStep(index=2, action="Take", state={"pc": "mid", **state}),
    ]
    charts.walk(graph, ["pc", "map"], Trace(steps=steps, violated="Rule"))
    start, mid = graph["nodes"]
    assert (start["steps"], mid["steps"], mid.get("bad"), start.get("bad")) == (
        [1],
        [2],
        True,
        None,
    )
    edge = next(item for item in graph["edges"] if item["from"] == start["id"])
    assert edge["steps"] == [2]


def test_a_chart_of_another_job_is_not_shown(home):
    root = make(home / "ledger", "a")
    system = SystemDir(root / "systems" / "a")
    chart = Chart(by=["pc"])
    cell = SimpleNamespace(
        job_id="now",
        best=None,
        cell=SimpleNamespace(variant="control:x", check=SimpleNamespace(chart=chart)),
    )
    path = charts.chart_path(system, "X-001", "model", "control:x")
    path.parent.mkdir(parents=True)
    path.write_text('{"job": "before"}')
    assert charts.read_chart(system, "X-001", "model", cell) is None
    path.write_text('{"job": "now", "by": ["pc"], "nodes": [{"id": "n0"}], "edges": []}')
    assert charts.read_chart(system, "X-001", "model", cell)["nodes"]
    chart.by = ["n"]
    assert charts.read_chart(system, "X-001", "model", cell) is None
    chart.by = ["pc"]
    # A graph with too many nodes is not shown, and not tried again with the same variables.
    path.write_text('{"job": "now", "by": ["pc"], "nodes": []}')
    assert charts.read_chart(system, "X-001", "model", cell) is None
    assert charts.settled(system, "X-001", "model", cell, ["pc"])
    assert not charts.settled(system, "X-001", "model", cell, ["n"])


def test_a_saved_graph_follows_the_selected_witness(home):
    system = SystemDir(home)
    chart = Chart(by=["pc"], title="Current")
    old = project(GRAPH.splitlines(), ["pc"])
    old["nodes"][1].update(bad=True, steps=[2])
    old["edges"][0]["steps"] = [2]
    path = charts.chart_path(system, "X-001", "model", "main")
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"job": "now", "by": ["pc"], "title": "Old", **old}))
    trace = Trace(steps=[TraceStep(index=1, action="Init", state={"pc": "start"})], violated="R")
    cell = SimpleNamespace(
        job_id="now",
        best=SimpleNamespace(outcome=SimpleNamespace(verdict="refuted", trace=trace)),
        cell=SimpleNamespace(variant="main", check=SimpleNamespace(chart=chart)),
    )
    revised = charts.read_chart(system, "X-001", "model", cell)
    assert revised["title"] == "Current"
    start, mid = revised["nodes"]
    assert start["steps"] == [1] and start["bad"]
    assert "steps" not in mid and "bad" not in mid
    assert all("steps" not in edge for edge in revised["edges"])


def test_chart_values_keep_spaces_inside_strings():
    nodes = [{"id": str(i), "values": {"x": value}} for i, value in enumerate(['"a b"', '"ab"'])]
    trace = Trace(steps=[TraceStep(index=1, action="Init", state={"x": "a b"})], violated="R")
    charts.walk({"nodes": nodes, "edges": []}, ["x"], trace)
    assert nodes[0].get("bad") and not nodes[1].get("bad")


def test_a_folder_of_ledgers_is_one_page(home):
    make(home / "all" / "one", "a")
    make(home / "all" / "two", "b", "X-002")
    roots = find_roots([home / "all"])
    assert [root.name for root in roots] == ["one", "two"]
    shelf = Shelf(roots)
    assert [item["slug"] for item in shelf.index(live=True)["systems"]] == ["a", "b"]
    assert shelf.find("b", "X-002")[1].claim.id == "X-002"
    assert shelf.find("a", "X-002") is None
    # The page of a running server also has a ledger that is started later.
    served = Shelf([home / "all"])
    make(home / "all" / "three", "c")
    assert [item["slug"] for item in served.index(live=True)["systems"]] == ["a", "c", "b"]
    with pytest.raises(RuntimeError, match="no ledger"):
        find_roots([home / "all" / "one" / "systems" / "a"])


def test_live_pages_refuse_unreadable_evidence_and_recover(home):
    root = make(home / "one", "a")
    other = make(home / "two", "b")
    client = TestClient(server.build_app(root, other), base_url="http://127.0.0.1")
    url = "/data/claims/a/X-001.json"
    assert client.get(url).status_code == 200
    path = root / "systems" / "a" / "claims" / "X-001.yaml"
    original = path.read_text()
    path.write_text("id: [")
    for requested in (url, "/data/index.json"):
        response = client.get(requested)
        assert response.status_code == 503
        assert "X-001.yaml" in response.json()["error"]
    with pytest.raises(RuntimeError, match=r"X-001\.yaml"):
        server.report([root, other])
    path.write_text(original)
    assert client.get(url).status_code == 200


def test_live_pages_notice_an_edit_older_than_the_newest_file(home):
    root = make(home / "one", "a")
    path = root / "systems" / "a" / "claims" / "X-001.yaml"
    os.utime(path, (1, 1))
    shelf = Shelf([root])
    assert shelf.find("a", "X-001")[1].claim.statement == "It holds."
    path.write_text(path.read_text().replace("It holds.", "It fails."))
    os.utime(path, (2, 2))
    assert shelf.find("a", "X-001")[1].claim.statement == "It fails."


def test_live_pages_notice_new_publication_metadata(home):
    root = make(home / "one", "a")
    shelf = Shelf([root])
    assert not shelf.index(live=True)["wins"]
    (root / "index.jsonl").touch()
    path = root / "results" / "2030-01" / "result" / "result.json"
    path.parent.mkdir(parents=True)
    row = {"id": "result", "date": "2030-01-01", "claims": ["a/X-001"]}
    for title in ("first", "updated"):
        path.write_text(json.dumps({**row, "title": title}))
        assert shelf.index(live=True)["wins"][0]["title"] == title


def test_report_refuses_a_change_between_the_index_and_the_detail(home, monkeypatch):
    root = make(home / "one", "a")

    def edit(*args, **kwargs):
        make(root, "b")
        return {}

    monkeypatch.setattr(snapshot, "claim_detail", edit)
    with pytest.raises(RuntimeError, match="changed while building"):
        server.report([root])


def test_each_requested_folder_must_have_a_ledger(home):
    root = make(home / "one", "a")
    with pytest.raises(RuntimeError, match="no ledger"):
        find_roots([root, home / "missing"])


def test_a_new_ledger_cannot_shadow_an_existing_system(home):
    make(home / "all" / "one", "a")
    shelf = Shelf([home / "all"])
    assert shelf.find("a", "X-001")
    make(home / "all" / "two", "a")
    with pytest.raises(RuntimeError, match="duplicate system"):
        shelf.find("a", "X-001")
    with pytest.raises(RuntimeError, match="duplicate system"):
        server.report([home / "all"])


def test_one_file_has_the_data_and_cannot_be_ended_by_it(home, monkeypatch):
    static = home / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text(
        '<link rel="icon" href="./assets/f.svg" /><script type="module" crossorigin src="./assets/i.js">'
        '</script><link rel="stylesheet" crossorigin href="./assets/i.css">'
    )
    (static / "assets" / "i.js").write_text("var a=new URL(`logo.svg`,import.meta.url).href;")
    (static / "assets" / "logo.svg").write_text("<svg/>")
    (static / "assets" / "cmu-serif-500-roman-x.woff2").write_bytes(b"font")
    (static / "assets" / "i.css").write_text(
        '@font-face{font-family:A;src:url(./cmu-serif-500-roman-x.woff2)format("woff2"),url(./y.ttf)}'
        '@font-face{font-family:B;src:url(./cmu-serif-700-roman-x.woff2)format("woff2")}p{margin:0}'
    )
    monkeypatch.setattr(onefile, "STATIC", static)
    page = onefile.build({"data/index.json": {"text": "</script><script>alert(1)</script>"}})
    assert "<script>alert(1)" not in page and "./assets" not in page and ".ttf" not in page
    assert page.count("@font-face") == 1 and "p{margin:0}" in page
    assert "data:font/woff2;base64,Zm9udA==" in page and "data:image/svg+xml" in page


def test_a_host_that_does_not_answer_is_left_out_for_a_time(home, monkeypatch):
    hosts.note_answer("w1", False)
    hosts.note_answer("w2", True)
    assert list(hosts.down_hosts()) == ["w1"]
    hosts.note_answer("w1", True)
    assert hosts.down_hosts() == {}
    hosts.note_answer("w1", False)
    monkeypatch.setattr(hosts, "DOWN_S", 0)
    assert hosts.down_hosts() == {}


@pytest.mark.parametrize(
    "error",
    [
        "ssh: connect to host 192.0.2.7 port 22: Operation timed out",
        "Connection closed by 192.0.2.7 port 22",
        "ssh: Could not resolve hostname box.example.org: nodename nor servname provided",
        "user@box.example.org: Permission denied (publickey).",
    ],
)
def test_an_error_of_ssh_does_not_show_the_address(error):
    host = hosts.Host(alias="w1", target="user@box.example.org")
    shown = hosts.without_address(host, error)
    assert "192.0.2.7" not in shown and "example.org" not in shown and "w1" in shown


def test_two_ledgers_do_not_share_a_queue(home, monkeypatch):
    make(home / "one", "a"), make(home / "two", "b")
    monkeypatch.chdir(home / "one")
    first = state_dir()
    monkeypatch.chdir(home / "two")
    assert state_dir() != first


def test_modules_are_fetched_before_the_run_and_only_then(home):
    root = make(home / "ledger", "a")
    base = root / "systems" / "a"
    (base / "harness").mkdir()
    (base / "harness" / "go.py").write_text("print(1)")
    (base / "harness" / "x_test.go").write_text("package x")
    config = {
        "script": "harness/go.py",
        "tools": ["go"],
        "modules": {"packages": ["./x"], "dir": "sub"},
        "overlay": {"x/x_test.go": "harness/x_test.go"},
    }
    check = Check(id="c", title="t", engine="python", subject="code", config=config)
    spec = ENGINES["python"].job(
        Context(SystemDir(base), BlobStore()), Cell(check, "main", "main", config)
    )
    fetch, run = spec.steps
    assert (fetch.net, run.net) == ("host", "none")
    assert fetch.argv[1:] == ["-C", "src/sub", "list", "-deps", "-test", "./x"]
    assert "--cache={cache}" in run.argv and spec.cache
    assert [item.path for item in spec.inputs] == ["go.py", "src/x/x_test.go"]


def test_exhibits_that_badstate_cannot_read_give_no_verdict():
    good = {"kind": "table", "title": "Rows", "columns": ["a"], "rows": [[None]], "wrong": [[0, 0]]}
    row = {"verdict": "holds", "strength": "sampled", "summary": "s", "cases": 1}
    assert reported({**row, "exhibits": [good]}).exhibits[0].rows == [[None]]
    with pytest.raises(ValueError):
        reported({**row, "exhibits": [{**good, "colour": "red"}]})


def test_a_state_chart_survives_its_attempt_file(home):
    root = make(home / "ledger", "a")
    system = SystemDir(root / "systems" / "a")
    edge = {"from": "a", "to": "b", "label": "go", "tone": "bad"}
    outcome = reported(
        {
            "verdict": "holds",
            "strength": "sampled",
            "summary": "s",
            "cases": 1,
            "exhibits": [
                {
                    "kind": "states",
                    "title": "t",
                    "nodes": [{"id": "a"}, {"id": "b"}],
                    "edges": [edge],
                }
            ],
        }
    )
    plain = {
        "job_id": "j",
        "run_id": "r",
        "claim": "X-001",
        "check": "c",
        "variant": "main",
        "role": "main",
        "engine": "python",
    }
    place = {
        "host": "h",
        "os": "linux",
        "arch": "x",
        "sandbox": "none",
        "tools": {},
        "inputs": {},
        "started": 0,
        "wall_ms": 1,
        "max_rss_mb": 1,
    }
    path = system.write_attempt(Attempt(attempt_id="a", outcome=outcome, **plain, **place))
    assert json.loads(path.read_text())["outcome"]["exhibits"][0]["edges"] == [edge]
    assert system.attempts("X-001")[0].outcome.exhibits[0].edges[0].from_ == "a"


def test_an_excerpt_is_the_pinned_source(home):
    repo = home / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "a.py").write_text("".join(f"line {number}\n" for number in range(1, 20)))
    git = [
        "git",
        "-C",
        str(repo),
        "-c",
        "user.name=a",
        "-c",
        "user.email=a@b",
        "-c",
        "commit.gpgsign=false",
    ]
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "a"], check=True)
    commit = subprocess.run(
        [*git, "rev-parse", "HEAD"], capture_output=True, text=True
    ).stdout.strip()
    root = make(home / "ledger", "a")
    source = {"type": "git", "repo": repo.as_uri(), "commit": commit}
    file = root / "systems" / "a" / "system.yaml"
    file.write_text(file.read_text() + f"source: {json.dumps(source)}\n")
    status = Shelf([root]).find("a", "X-001")[1]
    # Without a mirror on this machine there is nothing to show, and nothing is fetched.
    assert snapshot.excerpt(status, "a.py", "8-9") is None
    from badstate.engines.harness import mirror

    mirror(repo.as_uri(), commit)
    (repo / "a.py").write_text("changed\n")
    found = snapshot.excerpt(status, "a.py", "8-9")
    assert (found["first"], found["marks"]) == (5, [8, 9])
    assert found["text"].splitlines()[0] == "line 5" and found["text"].splitlines()[-1] == "line 12"
    assert snapshot.excerpt(status, "gone.py", "1") is None
    with pytest.raises(LedgerError):
        mirror("folder:none", "0" * 40)


def test_a_matrix_that_changes_no_query_is_refused(home):
    root = make(home / "ledger", "a")
    (root / "systems" / "a" / "q.smt2").write_text("(assert false)")
    context = Context(SystemDir(root / "systems" / "a"), BlobStore())
    config = {"file": "q.smt2"}
    plain = Check(id="c", title="t", engine="smt", subject="model", config=config)
    many = Check(
        id="c", title="t", engine="smt", subject="model", config=config, matrix={"N": [1, 2]}
    )
    engine = ENGINES["smt"]
    assert [engine.refuse(context, cell) for cell in engine.cells(plain)] == [None]
    assert all("no effect" in engine.refuse(context, cell) for cell in engine.cells(many))


def test_a_place_that_does_not_exist_is_an_error(home):
    repo = home / "repo"
    git = [
        "git",
        "-C",
        str(repo),
        "-c",
        "user.name=a",
        "-c",
        "user.email=a@b",
        "-c",
        "commit.gpgsign=false",
    ]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "a.py").write_text("one\ntwo\n")
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "a"], check=True)
    commit = subprocess.run(
        [*git, "rev-parse", "HEAD"], capture_output=True, text=True
    ).stdout.strip()
    root = make(home / "ledger", "a")
    base = root / "systems" / "a"
    source = {"type": "git", "repo": repo.as_uri(), "commit": commit}
    (base / "system.yaml").write_text(
        (base / "system.yaml").read_text() + f"source: {json.dumps(source)}\n"
    )
    claim = base / "claims" / "X-001.yaml"
    claim.write_text(
        claim.read_text()
        + 'anchors: [{file: a.py, lines: "1-2"}, {file: a.py, lines: "90-99"}, {file: b.py}]\n'
    )
    # Nothing is fetched to look at a place.
    assert snapshot.anchor_errors(SystemDir(base)) == []
    from badstate.engines.harness import mirror

    mirror(repo.as_uri(), commit)
    found = snapshot.anchor_errors(SystemDir(base))
    assert len(found) == 2 and "only 3 lines" in found[0] and "no file b.py" in found[1]
