"""Trace validation: is a log of the real program a behavior of the model?

Config: the TLC settings, plus `events` (a JSON file of event records) and `fields` (the fields
that the model reads). The engine writes module `TraceData` with the operator `Events`. The trace
module reads one event per step. TLC reports a deadlock at the first event that the model forbids.
"""

import json
from typing import Any

from ..protocol import JobInput, Result
from ..records import Outcome
from .base import Cell, Context
from .tlc import TlcEngine, constant


def read_log(text: str) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """The events of a log, and the digests of the code that wrote it."""
    data = json.loads(text)
    return data["events"], data.get("code", {})


def tla_value(value: Any) -> str:
    if isinstance(value, dict):
        return "[" + ", ".join(f"{key} |-> {tla_value(item)}" for key, item in value.items()) + "]"
    return constant(value)


def trace_module(events: list[dict[str, Any]], fields: list[str]) -> str:
    rows = [tla_value({field: event[field] for field in fields}) for event in events]
    body = ",\n  ".join(rows)
    return f"---- MODULE TraceData ----\nEXTENDS Integers, Sequences\nEvents == <<\n  {body}\n>>\n====\n"


class TraceEngine(TlcEngine):
    name = "trace"

    def events(self, context: Context, cell: Cell) -> list[dict[str, Any]]:
        events, _ = read_log(context.system.read(cell.config["events"]).decode())
        for change in cell.config.get("mutate", []):
            events = mutate(events, change)
        return events

    def refuse(self, context: Context, cell: Cell) -> str | None:
        return None if self.events(context, cell) else "the log has no events"

    def prepared(self, context: Context, cell: Cell) -> list[JobInput]:
        config = {**cell.config, "deadlock": True}
        question = Cell(cell.check, cell.variant, cell.role, config, cell.extra)
        module = trace_module(self.events(context, cell), config["fields"])
        return [*super().prepared(context, question), context.text_input("TraceData.tla", module)]

    def interpret(self, context: Context, cell: Cell, result: Result) -> Outcome:
        outcome = super().interpret(context, cell, result)
        if outcome.verdict == "holds":
            count = len(self.events(context, cell))
            if not count or outcome.stats.get("depth") != count + 1:
                return Outcome(
                    verdict="inconclusive",
                    summary="The search depth does not match one step per log event.",
                    stats={**outcome.stats, "events": count},
                )
            outcome.strength = "sampled"
            outcome.summary = "The model explains every event of the log."
        elif outcome.verdict == "refuted":
            outcome.strength = "sampled"
            if outcome.trace and outcome.trace.violated == "Deadlock":
                event = len(outcome.trace.steps)
                if event > len(self.events(context, cell)):
                    return Outcome(verdict="inconclusive", summary="The model stops after the log.")
                outcome.summary = f"The model cannot apply event {event} of the log."
            shorten(outcome)
        return outcome


def shorten(outcome: Outcome) -> None:
    """Keep the last events before the forbidden one. The whole state of a long log is too large."""
    if outcome.trace is None:
        return
    kept = outcome.trace.steps[-8:]
    for number, step in enumerate(kept, start=1):
        step.text = f"Event {step.index - 1} of the log: {step.action} by {step.actor or 'nobody'}."
        step.index, step.state, step.changed = number, {"event": step.index - 1}, []
        step.source = None
    outcome.trace.steps = kept


def mutate(events: list[dict[str, Any]], change: dict[str, Any]) -> list[dict[str, Any]]:
    """Damage a log for a control: `drop` or `duplicate` the nth event of a type, or `swap` two."""
    found = [index for index, event in enumerate(events) if event["type"] == change["type"]]
    index = found[change.get("nth", 0)]
    events = list(events)
    if change["kind"] == "drop":
        events.pop(index)
    elif change["kind"] == "duplicate":
        events.insert(index, events[index])
    elif change["kind"] == "swap":
        attempt = events[index]["attempt_id"]
        other = next(
            i
            for i, event in enumerate(events)
            if event["type"] == change["with"] and event["attempt_id"] == attempt
        )
        events[index], events[other] = events[other], events[index]
    return events
