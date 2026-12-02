"""The local web server. It listens on this machine only."""

import json
import shutil
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import onefile, snapshot
from .ledger import Ledger, LedgerError
from .public import public_claim, public_index
from .queue import Queue
from .shelf import Shelf, ShelfError
from .steering import add_note

STATIC = onefile.STATIC


def build_app(*folders: Path) -> Starlette:
    shelf = Shelf(list(folders))

    def unavailable(_request: Request, error: Exception) -> Response:
        return JSONResponse({"error": str(error)}, status_code=503)

    def index(_request: Request) -> Response:
        return JSONResponse(shelf.index(live=True))

    def claim(request: Request) -> Response:
        found = shelf.find(request.path_params["slug"], request.path_params["claim"])
        if found is None:
            return JSONResponse({"error": "no such claim"}, status_code=404)
        return JSONResponse(snapshot.claim_detail(request.path_params["slug"], found[1], code=True))

    def live(_request: Request) -> Response:
        queue = Queue()
        recent = queue.runs(1)
        if not recent:
            return JSONResponse({"run": None})
        run_id = recent[0]["run_id"]
        rows = queue.results(run_id)
        hosts: dict[str, dict[str, int]] = {}
        for row in rows:
            counts = hosts.setdefault(row["host"], {})
            counts[row["state"]] = counts.get(row["state"], 0) + 1
        return JSONResponse({"run": run_id, "progress": queue.progress(run_id), "hosts": hosts})

    async def steer(request: Request) -> Response:
        # A page on another site cannot send this header without permission from this server.
        if request.headers.get("x-badstate") != "1":
            return JSONResponse({"error": "missing header"}, status_code=403)
        body = json.loads(await request.body())
        try:
            reference = str(body["ref"])
            slug = reference.partition("/")[0]
            ledgers = [ledger for ledger, _ in shelf.all() if slug in ledger.systems]
            if not ledgers:
                raise ValueError(f"no system has the name {slug!r}")
            note = add_note(ledgers[0], reference, str(body["action"]), str(body.get("text", "")))
        except (KeyError, ValueError) as error:
            return JSONResponse({"error": str(error)}, status_code=400)
        return JSONResponse(note)

    def home(_request: Request) -> Response:
        return FileResponse(STATIC / "index.html")

    app = Starlette(
        exception_handlers={ShelfError: unavailable, LedgerError: unavailable},
        routes=[
            Route("/", home),
            Route("/data/index.json", index),
            Route("/data/claims/{slug}/{claim}.json", claim),
            Route("/data/live.json", live),
            Route("/api/steer", steer, methods=["POST"]),
            Mount("/assets", StaticFiles(directory=STATIC / "assets", check_dir=False)),
        ],
    )
    return HostGuard(app)


class HostGuard:
    """Reject other host names, so that a web page cannot reach this server through DNS."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            host = dict(scope["headers"]).get(b"host", b"").decode().rsplit(":", 1)[0]
            if host not in ("127.0.0.1", "localhost"):
                response = JSONResponse({"error": "host not allowed"}, status_code=403)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


def serve(folders: list[Path], port: int) -> None:
    uvicorn.run(build_app(*folders), host="127.0.0.1", port=port, log_level="warning")


def report(roots: list[Path]) -> str:
    """One HTML file with every page in it. It works without a server."""
    shelf = Shelf(roots)
    pages = shelf.all()
    index = shelf.index(live=True)
    visible = {claim["ref"] for system in index["systems"] for claim in system["claims"]}
    data: dict[str, object] = {"data/index.json": {**index, "live": False}}
    for _, statuses in pages:
        for slug, claims in statuses.items():
            for claim_id, status in claims.items():
                if f"{slug}/{claim_id}" not in visible:
                    continue
                detail = snapshot.claim_detail(slug, status, code=True)
                data[f"data/claims/{slug}/{claim_id}.json"] = detail
    if pages != shelf.all():
        raise ShelfError("A ledger changed while building the report. Try again.")
    return onefile.build(data)


def export(root: Path, target: Path, only: set[str] | None = None) -> int:
    """Write a static copy of the pages. It has no server and no steering.

    With `only`, the copy is public: it has only these systems, and `public` makes it coarse.
    """
    ledger = Ledger(root)
    found = snapshot.statuses(ledger)
    index = snapshot.index(ledger, found, live=False)
    if only is not None:
        found = {slug: claims for slug, claims in found.items() if slug in only}
        index = public_index(index, only)
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(STATIC, target)
    data = target / "data"
    data.mkdir()
    (data / "index.json").write_text(json.dumps(index))
    count = 1
    for slug, claims in found.items():
        (data / "claims" / slug).mkdir(parents=True)
        for claim_id, status in claims.items():
            detail = snapshot.claim_detail(slug, status)
            if only is not None:
                detail = public_claim(detail)
            (data / "claims" / slug / f"{claim_id}.json").write_text(json.dumps(detail))
            count += 1
    return count
