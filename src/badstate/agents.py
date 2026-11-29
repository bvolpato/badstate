"""Roles for agents, and the context that each role receives.

The person's own coding agent is the brain. `badstate brief <role> <claim>` prints what it needs.
A command in `~/.config/badstate/config.toml` lets badstate call an agent without a person:

    [agent]
    command = ["claude", "-p"]

No role can write an attempt, so no agent can write a verdict.
"""

import subprocess
import tomllib
from pathlib import Path

from .ledger import SystemDir
from .paths import config_dir
from .records import Claim

ROLES = Path(__file__).with_name("roles")


def roles() -> list[str]:
    return sorted(path.stem for path in ROLES.glob("*.md"))


def brief(role: str, system: SystemDir, claim: Claim | None) -> str:
    """The role text and the files that it needs, in one prompt."""
    parts = [(ROLES / f"{role}.md").read_text(), f"System: {system.slug}"]
    parts.append("## system.yaml\n" + (system.path / "system.yaml").read_text())
    if claim:
        parts.append(f"## claims/{claim.id}.yaml\n" + claim_text(system, claim))
        for check in claim.checks:
            for name in system.statement_files(check):
                path = system.file(name)
                if path.is_file():
                    parts.append(f"## {name}\n{path.read_text()}")
    return "\n\n".join(parts)


def claim_text(system: SystemDir, claim: Claim) -> str:
    for path in (system.path / "claims").glob("*.yaml"):
        text = path.read_text()
        if text.startswith(f"id: {claim.id}\n"):
            return text
    return ""


def command() -> list[str] | None:
    path = config_dir() / "config.toml"
    if not path.exists():
        return None
    return tomllib.loads(path.read_text()).get("agent", {}).get("command")


def ask(prompt: str, timeout: int = 900) -> str:
    """Send one prompt to the configured agent. It costs money, so it needs configuration."""
    argv = command()
    if not argv:
        raise RuntimeError("no agent is configured: set [agent] command in config.toml")
    done = subprocess.run(argv, input=prompt, capture_output=True, text=True, timeout=timeout)
    if done.returncode != 0:
        raise RuntimeError(f"the agent failed: {done.stderr[-500:]}")
    return done.stdout
