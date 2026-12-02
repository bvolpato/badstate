"""The records of a ledger. People and agents write systems, claims, and explanations.

Only the runner writes attempts. docs/EVIDENCE.md describes how attempts become a verdict.
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Verdict = Literal["holds", "refuted", "inconclusive"]
Strength = Literal["sampled", "bounded", "proved"]
Subject = Literal["model", "validated-model", "code"]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid")


# System


class Source(Record):
    type: Literal["inline", "git", "folder"] = "inline"
    repo: str = ""
    commit: str = ""
    path: str = ""
    include: list[str] = Field(default_factory=list)


class Anchor(Record):
    """A place in the source, at the pinned commit."""

    file: str
    lines: str = ""


class Component(Record):
    id: str
    title: str
    kind: str = "function"
    summary: str = ""
    source: Anchor | None = None


class Edge(Record):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    from_: str = Field(alias="from")
    to: str
    label: str = ""


class StateItem(Record):
    id: str
    owner: str
    title: str
    durable: bool = False


class Action(Record):
    id: str
    component: str
    title: str
    atomic: bool = True
    source: Anchor | None = None


class Atlas(Record):
    components: list[Component] = Field(default_factory=list)
    edges: list[Edge] = Field(default_factory=list)
    state: list[StateItem] = Field(default_factory=list)
    actions: list[Action] = Field(default_factory=list)
    faults: list[str] = Field(default_factory=list)


class Lab(Record):
    """A search space whose points are jobs. Each axis has ordered options, weakest first."""

    title: str
    summary: str = ""
    axes: dict[str, list[str]]
    checks: list[str]


class System(Record):
    slug: str
    title: str
    kind: Literal["toy", "algorithm", "system", "protocol"]
    summary: str
    order: int = 100
    source: Source = Field(default_factory=Source)
    atlas: Atlas = Field(default_factory=Atlas)
    labs: list[Lab] = Field(default_factory=list)


# Claims


class Control(Record):
    """A run with a known answer. Most controls must fail: they show that the check sees a fault.

    A check that expects `refuted` uses a control that must hold.
    """

    id: str
    title: str
    expect: Literal["holds", "refuted"] = "refuted"
    # A negative control can require a particular violation in the recorded trace.
    violated: str = ""
    # Engine settings that differ from the main run.
    set: dict[str, Any] = Field(default_factory=dict)


class Chart(Record):
    """How to draw the states of a model: states with the same values of these variables are one node."""

    by: list[str]
    title: str = ""


class Check(Record):
    id: str
    title: str
    engine: Literal["tlc", "lean", "smt", "python", "cargo", "trace"]
    subject: Subject
    # `refuted` documents a known fault, such as a historical bug.
    expect: Literal["holds", "refuted"] = "holds"
    config: dict[str, Any]
    matrix: dict[str, list[Any]] = Field(default_factory=dict)
    controls: list[Control] = Field(default_factory=list)
    # The points of the matrix that must hold. Every other point must be refuted.
    safe_when: dict[str, Any] = Field(default_factory=dict)
    bounds: str = ""
    assumptions: list[str] = Field(default_factory=list)
    narrate: dict[str, str] = Field(default_factory=dict)
    # A picture of the model. It is not evidence, so it is not part of a job or of a review.
    chart: Chart | None = None
    # `CLAIM/CHECK` of a trace check. Without its support, the subject is only `model`.
    validated_by: str = ""


class Claim(Record):
    id: str
    title: str
    statement: str
    kind: Literal["invariant", "liveness", "equivalence", "contract", "assumption", "bound"]
    origin: Literal["stated", "implied", "trace", "contract", "mutation", "hypothesis"]
    why: str = ""
    anchors: list[Anchor] = Field(default_factory=list)
    depends_on: list[str] = Field(default_factory=list)
    checks: list[Check]
    # A claim can die: the model was wrong, the state is unreachable, or it duplicates another.
    dead: str = ""


class Sentence(Record):
    text: str
    # `check:ID`, `claim:ID`, `obligation:CHECK/ID`, `step:CHECK/VARIANT#N`, `source:FILE#LINES`
    refs: list[str] = Field(default_factory=list)


class Explanation(Record):
    """A result in plain words. It adds no evidence, and it cannot change a verdict."""

    claim: str
    author: str
    summary: list[Sentence]
    next: list[Sentence] = Field(default_factory=list)
    # One line that a person understands without the code.
    headline: str = ""
    # How bad a refuted claim is for a user. A claim that holds has none.
    severity: Literal["", "critical", "high", "medium", "low"] = ""
    # Who sees what, and when.
    impact: str = ""
    # The scenario, one beat per sentence, in the order of time.
    story: list[Sentence] = Field(default_factory=list)
    # What repairs the fault, and which run shows that.
    fix: list[Sentence] = Field(default_factory=list)
    # What the result does not show.
    limits: list[Sentence] = Field(default_factory=list)

    @property
    def sentences(self) -> list[Sentence]:
        """Every sentence that needs a reference."""
        return [*self.summary, *self.story, *self.fix]


class Review(Record):
    """A reader compares a formal statement with its plain sentence. The digest pins both."""

    claim: str
    check: str
    digest: str
    author: str
    reader: str
    verdict: Literal["faithful", "unfaithful", "partial"]
    notes: str

    @property
    def independent(self) -> bool:
        reader, author = self.reader.strip().casefold(), self.author.strip().casefold()
        return bool(reader and author and reader != author)


AssessmentKind = Literal["bug", "conditional", "expected", "supported", "unresolved"]


class Assessment(Record):
    """A private judgment about the contract. It cannot set a checker verdict."""

    kind: AssessmentKind
    reason: str = Field(min_length=1)
    digest: str


# Machine records


class TraceStep(Record):
    index: int
    action: str
    actor: str = ""
    text: str = ""
    state: dict[str, Any]
    changed: list[str] = Field(default_factory=list)
    # The number of an earlier step whose effect this step observes.
    source: int | None = None


class Trace(Record):
    steps: list[TraceStep]
    actors: list[str] = Field(default_factory=list)
    violated: str = ""
    loop_to: int | None = None


class Obligation(Record):
    """One statement of a Lean proof, and whether it was checked."""

    id: str
    statement: str
    proved: bool
    uses: list[str] = Field(default_factory=list)
    type: str = ""
    axioms: list[str] = Field(default_factory=list)
    kernel: bool = False
    control: bool = False
    file: str = ""
    error: str = ""


class ChartNode(Record):
    id: str
    title: str = ""
    note: str = ""
    tone: Literal["plain", "start", "good", "bad", "muted"] = "plain"


class ChartEdge(Record):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    from_: str = Field(alias="from")
    to: str
    label: str = ""
    tone: Literal["plain", "good", "bad", "muted"] = "plain"


class Exhibit(Record):
    """Something to look at: a table, code, or a chart of states. It is an illustration of a run."""

    kind: Literal["table", "code", "states", "text"]
    title: str
    # Two exhibits with the sides `expected` and `actual` are shown next to each other.
    side: Literal["", "expected", "actual"] = ""
    note: str = ""
    # table: `wrong` has [row, column] pairs, counted from 0.
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)
    wrong: list[list[int]] = Field(default_factory=list)
    # code and text: `marks` has line numbers, counted from 1.
    language: str = ""
    text: str = ""
    marks: list[int] = Field(default_factory=list)
    # states
    nodes: list[ChartNode] = Field(default_factory=list)
    edges: list[ChartEdge] = Field(default_factory=list)

    @field_validator("columns", "rows", "wrong", "marks", "nodes", "edges", mode="before")
    @classmethod
    def no_list(cls, value: Any) -> Any:
        """Go writes an empty list as null."""
        return [] if value is None else value


class Outcome(Record):
    verdict: Verdict
    strength: Strength | None = None
    summary: str
    stats: dict[str, Any] = Field(default_factory=dict)
    trace: Trace | None = None
    counterexample: dict[str, Any] | None = None
    exhibits: list[Exhibit] | None = None
    obligation: Obligation | None = None
    detail: str = ""


class Attempt(Record):
    attempt_id: str
    job_id: str
    run_id: str
    claim: str
    check: str
    variant: str
    role: Literal["main", "control", "obligation"]
    engine: str
    host: str
    os: str
    arch: str
    sandbox: str
    tools: dict[str, str]
    inputs: dict[str, str]
    started: float
    wall_ms: int
    max_rss_mb: int
    outcome: Outcome
