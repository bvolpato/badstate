"""The job format. docs/PROTOCOL.md describes the messages and the state machine."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .canon import digest

PROTOCOL = 1


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class JobInput(Strict):
    path: str
    sha256: str
    unpack: bool = False
    exec: bool = False


class Step(Strict):
    argv: list[str]
    env: dict[str, str] = Field(default_factory=dict)
    net: Literal["none", "host"] = "none"
    timeout_s: int | None = None
    allow_failure: bool = False


class Limits(Strict):
    wall_s: int = 600
    cpus: int = 1
    memory_mb: int = 4096


class JobSpec(Strict):
    """One question for a worker. The same question has the same `job_id` on every host."""

    protocol: int = PROTOCOL
    engine: str
    inputs: list[JobInput]
    tools: list[str] = Field(default_factory=list)
    tool_versions: dict[str, str] = Field(default_factory=dict)
    needs: list[str] = Field(default_factory=list)
    steps: list[Step]
    limits: Limits = Field(default_factory=Limits)
    collect: list[str] = Field(default_factory=list)
    cache: str | None = None
    # A label that separates otherwise equal jobs, such as a random seed.
    salt: str = ""

    def body(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude_none=True)

    @property
    def job_id(self) -> str:
        return digest(self.body())

    def wire(self) -> dict[str, Any]:
        """The form that a worker receives."""
        return {**self.body(), "job_id": self.job_id}

    def blobs(self) -> list[str]:
        return sorted({item.sha256 for item in self.inputs})


class Output(BaseModel):
    path: str
    sha256: str
    size: int
    truncated: bool = False


class StepResult(BaseModel):
    state: str
    exit: int | None
    wall_ms: int


class Result(BaseModel):
    """What happened. It has no verdict: an engine derives that on the controller."""

    protocol: int
    job_id: str
    attempt_id: str
    outcome: Literal["exited", "timeout"]
    steps: list[StepResult]
    outputs: list[Output]
    sandbox: str
    os: str
    arch: str
    tools: dict[str, str]
    started: float
    ended: float
    cpu_ms: int
    max_rss_mb: int

    def output(self, path: str) -> Output | None:
        return next((item for item in self.outputs if item.path == path), None)
