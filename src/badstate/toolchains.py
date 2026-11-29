"""Pinned toolchains and the digest that each platform uses."""

import tomllib
from functools import cache
from pathlib import Path
from typing import Any

PINS = Path(__file__).with_name("toolchains.toml")


# Tools that one system pins in its `tools.toml`, such as a released binary of the system.
_extra: dict[str, Any] = {}


@cache
def _base() -> dict[str, Any]:
    return tomllib.loads(PINS.read_text())


def pins() -> dict[str, Any]:
    return {**_base(), **_extra}


def register(path: Path) -> None:
    if not path.exists():
        return
    for name, entry in tomllib.loads(path.read_text()).items():
        if name in _base():
            raise ValueError(f"{path}: {name} is a built-in tool")
        _extra[name] = entry


def version(name: str) -> str:
    return pins()[name]["version"]


def resolve(name: str, os_name: str, arch: str) -> dict[str, Any] | None:
    """The archive of a tool for one platform, or None if the platform has no pin."""
    entry = pins()[name]
    archive = entry.get(f"{os_name}-{arch}") or entry.get("any")
    return {"name": name, **archive} if archive else None


def supported(names: list[str], os_name: str, arch: str) -> bool:
    return all(resolve(name, os_name, arch) for name in names)
