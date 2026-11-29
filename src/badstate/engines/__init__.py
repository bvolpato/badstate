"""Checkers behind one contract. See `base.Engine`."""

from .base import Cell, Context, Engine
from .harness import CargoEngine, PythonEngine
from .lean import LeanEngine
from .smt import SmtEngine
from .tlc import TlcEngine
from .trace import TraceEngine

ENGINES: dict[str, Engine] = {
    engine.name: engine
    for engine in (
        TlcEngine(),
        LeanEngine(),
        SmtEngine(),
        PythonEngine(),
        CargoEngine(),
        TraceEngine(),
    )
}

__all__ = ["ENGINES", "Cell", "Context", "Engine"]
