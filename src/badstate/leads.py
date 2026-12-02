"""Where to look first in a source that nobody has read: files that rank high, and old fixes.

A lead is a hint for a reader. It is never evidence.
"""

import math
import re
import subprocess
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

LANGUAGES = {
    "Python": (".py",),
    "Go": (".go",),
    "Rust": (".rs",),
    "JavaScript": (".js", ".mjs", ".cjs", ".jsx"),
    "TypeScript": (".ts", ".tsx", ".mts"),
    "Java": (".java",),
    "Kotlin": (".kt",),
    "Scala": (".scala",),
    "C": (".c", ".h"),
    "C++": (".cc", ".cpp", ".cxx", ".hpp"),
    "C#": (".cs",),
    "Ruby": (".rb",),
    "Swift": (".swift",),
    "Zig": (".zig",),
    "Elixir": (".ex", ".exs"),
    "Erlang": (".erl",),
    "PHP": (".php",),
    "TLA+": (".tla",),
    "Lean": (".lean",),
}
BY_SUFFIX = {suffix: name for name, suffixes in LANGUAGES.items() for suffix in suffixes}

# What makes a file a lead, and how much. Bad states hide where an order of steps matters.
KINDS: dict[str, tuple[float, re.Pattern]] = {
    name: (weight, re.compile(pattern))
    for name, weight, pattern in (
        (
            "shared state",
            3.0,
            r"\b(?:R?W?Mutex|RwLock|Semaphore|Condvar|Condition|ReentrantLock|synchronized|volatile"
            r"|Atomic\w*|atomic|pthread_\w+|WaitGroup|compare_exchange\w*|CompareAndSwap\w*|setnx)\b"
            r"|\bsync\.\w|threading\.|asyncio\.|\bselect \{|\bgo func\b|\bchan\b|tokio::"
            r"|Promise\.(?:all|race|any)|\bthread::",
        ),
        (
            "durable state",
            2.5,
            r"\b(?:fsync|fdatasync|sync_all|sync_data|rollback|checkpoint|journal|wal|WAL|commit)\b"
            r"|\b(?:os\.replace|os\.rename|fs::rename|os\.Rename|renameSync)\b|\btransaction",
        ),
        (
            "versions",
            2.0,
            r"(?i)\b(?:epoch|generation|revision|lease|fencing|etag|nonce|sequence|seqno|lsn"
            r"|idempoten\w+|optimistic|term)\b",
        ),
        (
            "time and retries",
            1.5,
            r"(?i)\b(?:retry|retries|backoff|timeout|deadline|heartbeat|ttl|expir\w+|debounce)\b",
        ),
        (
            "stated assumptions",
            2.0,
            r"\b(?:assert\w*|debug_assert\w*|unreachable|invariant|SAFETY|precondition)\b"
            r"|(?i:should never|must never|cannot happen|can't happen|impossible|must be held"
            r"|caller must|at most once|exactly once)",
        ),
        ("doubts", 2.5, r"\b(?:FIXME|XXX|HACK)\b|(?i:race condition|\bracy\b|deadlock|data loss)"),
        (
            "arithmetic",
            1.0,
            r"\b(?:wrapping|saturating|checked|overflowing)_\w+|(?i:overflow|underflow|off.by.one)"
            r"|\bas [iu](?:8|16|32|64|size)\b|<<\s*\d|>>>?\s*\d",
        ),
        (
            "transformations",
            1.5,
            r"(?i)\b(?:encode|decode|serialize|deserialize|marshal|unmarshal|normalize|rewrite"
            r"|simplify|aggregate|deduplicate)\w*\b",
        ),
        ("unsafe", 1.5, r"\bunsafe\b|\bunchecked\w*|UnsafeCell|memcpy|reinterpret_cast"),
    )
}

QUESTIONS = {
    "shared state": "Can two callers see a result that neither order of their calls permits?",
    "durable state": "After a restart, which acknowledged changes must still be visible?",
    "versions": "Can a late update overwrite the result of a newer one?",
    "time and retries": "If an answer is late and a caller retries, how many operations take effect?",
    "stated assumptions": "Which caller enforces this condition, including on an error path?",
    "doubts": "Does a public operation still reach the case described here?",
    "arithmetic": "At a supported limit, does the result agree with exact arithmetic?",
    "transformations": "Does the result preserve the promised meaning of empty or repeated values?",
    "unsafe": "Does this operation agree with a simpler implementation on the same inputs?",
}

SKIP_PARTS = {
    *("test", "tests", "testdata", "testing", "__tests__", "spec", "specs", "fixtures", "mocks"),
    *("vendor", "third_party", "node_modules", "dist", "build", "target", "out", "generated"),
    *("docs", "doc", "examples", "example", "bench", "benches", "benchmark", "benchmarks"),
}
SKIP_NAME = re.compile(
    r"(?:_test\.\w+|^test_.*|^(?:test|tests|bench|benchmark)\.\w+|\.(?:test|spec)\.\w+|[.-]d\.ts"
    r"|\.pb\.\w+|_pb2\w*\.py|\.min\.js|conftest\.py"
    r"|Tests?\.(?:java|kt|cs)|_generated\.\w+|\.gen\.\w+)$"
)
FIX = re.compile(
    r"(?i)\b(?:races?|racy|deadlock\w*|livelock\w*|corrupt\w*|data loss|lost|stale|leak\w*|overflow\w*"
    r"|underflow|off.by.one|duplicate\w*|hang\w*|panic\w*|crash\w*|inconsisten\w+|toctou|use.after.free"
    r"|double.(?:free|close|count\w*)|reorder\w*|out of order|atomic\w*|wrong result)\b"
)
MAX_BYTES = 2_000_000


@dataclass
class FileLead:
    file: str
    score: float
    lines: int
    why: dict[str, int]
    look: list[str]
    question: str = ""


@dataclass
class Leads:
    languages: dict[str, int] = field(default_factory=dict)
    files: list[FileLead] = field(default_factory=list)
    # Old fixes. The code before a fix is a good control.
    fixes: list[dict[str, str]] = field(default_factory=list)
    focus: str = ""
    # The commit of a working copy that the snapshot was taken from.
    base: str = ""

    def record(self) -> dict[str, Any]:
        return {key: value for key, value in asdict(self).items() if value}


def is_code(name: str) -> bool:
    """Code that runs in production, as far as its name can tell."""
    parts = name.lower().split("/")
    skipped = any(part in SKIP_PARTS or part.startswith(".") for part in parts[:-1])
    suffix = Path(name).suffix
    return suffix in BY_SUFFIX and not skipped and not SKIP_NAME.search(name.rsplit("/", 1)[-1])


def score_file(name: str, text: str) -> FileLead | None:
    counts: Counter[str] = Counter()
    look: dict[str, list[str]] = {}
    rows = text.splitlines()
    for number, row in enumerate(rows, start=1):
        if len(row) > 400:
            continue
        for kind, (_, pattern) in KINDS.items():
            if pattern.search(row):
                counts[kind] += 1
                if len(look.setdefault(kind, [])) < 2:
                    look[kind].append(f"{number}: {row.strip()[:110]}")
    if not counts:
        return None
    # Many kinds in one file count more than many lines of one kind.
    total = sum(KINDS[kind][0] * min(math.log2(1 + count), 4) for kind, count in counts.items())
    size = 1 + max(0.0, math.log10(len(rows) / 300)) if rows else 1
    # Keep a location for each kind before showing a second example.
    shown = list(
        dict.fromkeys(lines[i] for i in range(2) for lines in look.values() if i < len(lines))
    )
    shown = shown[: max(8, len(look))]
    shown.sort(key=lambda line: int(line.partition(":")[0]))
    return FileLead(name, round(total / size, 1), len(rows), dict(counts.most_common()), shown)


def shortlist(files: list[FileLead], limit: int) -> list[FileLead]:
    """Start with the highest score. Then vary the questions and directories."""
    directories: Counter[str] = Counter()
    asked: Counter[str] = Counter()
    remaining = {item.file: item for item in files}
    found = []

    def rank(item: FileLead) -> tuple:
        count = directories[item.file.rpartition("/")[0]]
        repeats = min(asked[kind] for kind in item.why)
        return (repeats, count > 0, -item.score / (1 + count), item.file)

    while remaining and len(found) < limit:
        item = min(remaining.values(), key=rank)
        del remaining[item.file]
        directories[item.file.rpartition("/")[0]] += 1
        kind = min(item.why, key=lambda key: (asked[key], -item.why[key], key))
        asked[kind] += 1
        item.question = QUESTIONS[kind]
        found.append(item)
    return found


def scan(base: Path, limit: int = 20) -> Leads:
    """Rank the files of a directory."""
    languages: Counter[str] = Counter()
    found = []
    for path in sorted(base.rglob("*")):
        name = path.relative_to(base).as_posix()
        if path.is_symlink() or not path.is_file() or not is_code(name):
            continue
        if path.stat().st_size > MAX_BYTES:
            continue
        text = path.read_text(errors="replace")
        languages[BY_SUFFIX[path.suffix]] += text.count("\n")
        lead = score_file(name, text)
        if lead:
            found.append(lead)
    return Leads(languages=dict(languages.most_common()), files=shortlist(found, limit))


def old_fixes(git: list[str], commit: str, limit: int = 15) -> list[dict[str, str]]:
    """Commits whose subject names a fault that this program can find. Newest first."""
    done = subprocess.run(
        [*git, "log", "--no-merges", "-n", "5000", "--format=%H%x09%cs%x09%s", commit, "--"],
        capture_output=True,
    )
    rows = []
    for line in done.stdout.decode(errors="replace").splitlines():
        sha, _, rest = line.partition("\t")
        day, _, subject = rest.partition("\t")
        if FIX.search(subject) and re.search(
            r"(?i)\b(?:fix\w*|bug\w*|prevent\w*|avoid\w*)\b", subject
        ):
            rows.append({"commit": sha, "date": day, "subject": subject[:140]})
        if len(rows) == limit:
            break
    return rows
