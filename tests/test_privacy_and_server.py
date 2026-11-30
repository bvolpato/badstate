import subprocess

import pytest
from starlette.testclient import TestClient

from badstate.privacy import scan
from badstate.server import build_app


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    root = tmp_path / "repo"
    (root / "systems").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    return root


def test_a_private_host_is_found_in_a_new_file(repo, tmp_path):
    config = tmp_path / "config" / "badstate"
    config.mkdir(parents=True)
    (config / "hosts.toml").write_text('[hosts.w1]\ntarget = "secret-host-7"\n')
    (config / "private-patterns.txt").write_text("# names\nacme corp\n")
    (repo / "good.md").write_text("host w1 ran it\n")
    assert scan(repo) == []
    (repo / "bad.md").write_text("ok\nssh secret-host-7\n")
    (repo / "worse.md").write_text("made at ACME Corp\n")
    found = scan(repo)
    assert [item.split(": ")[0] for item in found] == ["bad.md:2", "worse.md:1"]


def test_the_server_rejects_other_names_and_other_sites(repo):
    client = TestClient(build_app(repo), base_url="http://127.0.0.1")
    assert client.get("/data/index.json").status_code == 200
    other = TestClient(build_app(repo), base_url="http://evil.example")
    assert other.get("/data/index.json").status_code == 403
    body = {"ref": "a/b", "action": "note", "text": "x"}
    assert client.post("/api/steer", json=body).status_code == 403
    allowed = client.post("/api/steer", json=body, headers={"x-badstate": "1"})
    assert allowed.status_code == 400 and "no system has the name" in allowed.json()["error"]
