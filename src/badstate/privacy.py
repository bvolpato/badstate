"""Look for private facts in files that Git tracks, and in the whole history.

Host addresses, account names, and internal names stay in `~/.config/badstate`, and never in a
repository that is public or can become public. `private-patterns.txt` there has one regular expression per line.
"""

import getpass
import os
import re
import subprocess
from pathlib import Path

from .hosts import load_hosts
from .paths import config_dir

GENERIC = [
    r"/Users/[a-z][\w.-]+",
    r"/home/[a-z][\w.-]+",
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"\bgh[pousr]_[A-Za-z0-9]{20,}",
    r"\bAKIA[0-9A-Z]{16}\b",
    r"\bsk-[A-Za-z0-9-]{20,}",
]


def patterns() -> list[re.Pattern]:
    found = [re.compile(item) for item in GENERIC]
    for host in load_hosts().values():
        for value in (host.target, host.root):
            if value:
                found.append(re.compile(re.escape(value)))
    user = getpass.getuser()
    # The account of a build service is a common word, such as `runner`.
    if len(user) > 3 and not os.environ.get("GITHUB_ACTIONS"):
        found.append(re.compile(rf"\b{re.escape(user)}\b"))
    path = config_dir() / "private-patterns.txt"
    if path.exists():
        lines = [line.strip() for line in path.read_text().splitlines()]
        found += [re.compile(line, re.IGNORECASE) for line in lines if line and line[0] != "#"]
    return found


def search(text: str) -> list[str]:
    """Lines of a text that match a private pattern. It names the line and not the pattern."""
    checks = patterns()
    return [
        f"line {number}"
        for number, line in enumerate(text.splitlines(), start=1)
        if any(pattern.search(line) for pattern in checks)
    ]


def names_in(root: Path, listed: bool) -> list[str]:
    """Files that Git tracks or would track. Without Git, every file."""
    if not listed:
        paths = [path.relative_to(root) for path in root.rglob("*") if path.is_file()]
        return sorted(path.as_posix() for path in paths if path.parts[0] != ".git")
    command = ["ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    done = subprocess.run(["git", "-C", str(root), *command], capture_output=True, check=True)
    return [name for name in done.stdout.decode().split("\0") if name]


def scan(root: Path, history: bool = False, listed: bool = True) -> list[str]:
    git = ["git", "-C", str(root)]
    checks, problems = patterns(), []
    for name in names_in(root, listed):
        path = root / name
        if not path.is_file():
            continue
        try:
            text = path.read_text()
        except UnicodeDecodeError:
            continue
        for number, line in enumerate(text.splitlines(), start=1):
            for pattern in checks:
                if pattern.search(line):
                    problems.append(f"{name}:{number}: matches a private pattern")
                    break
    if history:
        log = subprocess.run(
            [*git, "log", "--all", "-p", "--format=commit %H%n%an %s%n%b"],
            capture_output=True,
            check=True,
        )
        commit = ""
        for line in log.stdout.decode(errors="replace").splitlines():
            if line.startswith("commit "):
                commit = line[7:17]
            elif any(pattern.search(line) for pattern in checks):
                problems.append(f"history {commit}: matches a private pattern")
    return problems


# Facts that a public directory must not have, beyond the private patterns of this machine.
PUBLIC = {
    "email address": re.compile(r"\b[\w.+-]+@[\w-]+\.[a-z]{2,}\b", re.IGNORECASE),
    # Versions such as 21.0.13.1 look like public addresses, so this names private ranges only.
    "private address": re.compile(
        r"\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01])|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))"
        r"\.\d{1,3}\.\d{1,3}\b"
    ),
    "home directory": re.compile(r"(?:/Users/|/home/|C:\\\\Users\\\\)\w+"),
    "temporary directory": re.compile(r"/var/folders/|/private/tmp/|/tmp/claude"),
    "internal host": re.compile(r"\b[\w-]+\.(?:internal|corp|intra|lan|local)\b"),
    "instance identifier": re.compile(r"\bi-[0-9a-f]{17}\b"),
    "source map": re.compile(r"sourceMappingURL"),
}

# License notices name their authors, and must stay as they are.
NOTICES = ("OFL.txt", "THIRD-PARTY.txt")


def audit(target: Path, words: list[str]) -> list[str]:
    """Search every file of a directory, and the text inside binary files, before it goes public.

    `words` are names under an embargo. The report names the file and the kind, and not the text.
    """
    checks, problems = patterns(), []
    for name in names_in(target, listed=False):
        data = (target / name).read_bytes()
        text = data.decode("utf-8", errors="replace")
        kinds = {kind for kind, pattern in PUBLIC.items() if pattern.search(text)}
        if name.rsplit("/", 1)[-1] in NOTICES:
            kinds.discard("email address")
        if any(pattern.search(text) for pattern in checks):
            kinds.add("private pattern")
        if any(word in text or word in name for word in words):
            kinds.add("embargoed name")
        problems += [f"{name}: {kind}" for kind in sorted(kinds)]
    return problems
