import re
from dataclasses import dataclass, field
from functools import reduce
from pathlib import PurePosixPath
from typing import Final, Literal, final
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.schema import closed_record

DRIVE: Final = re.compile(r"[A-Za-z]:/")


@final
@closed_record
@dataclass(frozen=True, slots=True)
class Finding:
    rule: str
    message: str
    path: str | None = None
    line: int | None = None


@final
@dataclass(frozen=True, slots=True)
class Verdict:
    status: Literal["passed", "failed", "flaky", "skipped"]
    reason: str | None = None
    fix: str | None = None
    findings: FrozenList[Finding] = field(default_factory=FrozenList)
    passed: FrozenList[str] = field(default_factory=FrozenList)
    owned: FrozenOrderedDict[str, FrozenList[Finding]] = field(
        default_factory=FrozenOrderedDict
    )


@final
@dataclass(frozen=True, slots=True)
class Outcome:
    lines: FrozenList[str] = field(default_factory=FrozenList)
    status: int = 0
    writes: FrozenOrderedDict[str, str] = field(
        default_factory=FrozenOrderedDict
    )
    findings: FrozenList[Finding] = field(default_factory=FrozenList)


def matches(path: str, glob: str) -> bool:
    return PurePosixPath(path).full_match(glob)


def posix(path: str) -> str:
    return path.replace("\\", "/")


def resolve_part(parts: FrozenList[str], part: str) -> FrozenList[str]:
    if part == "." or (not part and parts):
        return parts
    if part == ".." and parts and next(reversed(parts)) != "..":
        return parts if parts == ("",) else parts[:-1]
    return FrozenList((*parts, part))


def normalized(path: str) -> str:
    empty: FrozenList[str] = FrozenList()
    return "/".join(reduce(resolve_part, posix(path).split("/"), empty))


def absolute(path: str, cwd: str) -> str:
    path = posix(path)
    if path.startswith("/") or DRIVE.match(path):
        return path
    return f"{posix(cwd)}/{path}"


def relative(path: str, cwd: str) -> str:
    return normalized(absolute(path, cwd)).removeprefix(f"{normalized(cwd)}/")


def within(module: str, roots: Sequence[str]) -> bool:
    return any(
        module == root or module.startswith(f"{root}.") for root in roots
    )


def summarized(
    lines: Sequence[str], passing: str = "All checks passed"
) -> Outcome:
    summary = f"Found {len(lines)} issues" if lines else passing
    return Outcome(FrozenList((*lines, summary)), 1 if lines else 0)


def listing(lines: Sequence[str]) -> Outcome:
    return Outcome(FrozenList(line for line in lines if line))


def stamped_status(stamp: str, measured: Sequence[str]) -> int | None:
    lines = FrozenList(stamp.splitlines())
    if not lines or lines[1:] != FrozenList(measured):
        return None
    return int(next(iter(lines)))


@final
@dataclass(frozen=True, slots=True)
class Missing:
    pass


def required[K, V](mapping: Mapping[K, V], key: K) -> V:
    value = mapping.get(key, Missing())
    if isinstance(value, Missing):
        raise KeyError(key)
    return value


def text(texts: Mapping[str, str], path: str) -> str:
    return texts.get(path, "")


def reach(
    names: FrozenOrderedSet[str], edges: Mapping[str, Sequence[str]]
) -> FrozenOrderedSet[str]:
    more = FrozenOrderedSet(
        other
        for name in names
        for other in edges.get(name, ())
        if other not in names
    )
    return reach(names | more, edges) if more else names


def any_match(path: str, globs: Sequence[str]) -> bool:
    return any(matches(path, glob) for glob in globs)
