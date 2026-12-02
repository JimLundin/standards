import re
from dataclasses import dataclass, field
from functools import reduce
from pathlib import PurePosixPath
from typing import cast
lazy from collections.abc import Mapping, Sequence

from ordered import FrozenList, FrozenOrderedDict

from checks.base.decoding import closed_record

DRIVE = re.compile(r"[A-Za-z]:/")


@dataclass(frozen=True, slots=True)
class Inputs:
    texts: FrozenOrderedDict[str, str] = field(
        default_factory=FrozenOrderedDict
    )
    stdin: str = ""
    cwd: str = ""


@dataclass(frozen=True, slots=True)
class Request:
    paths: FrozenList[str] = field(default_factory=FrozenList)
    stdin: bool = False


@closed_record
@dataclass(frozen=True, slots=True)
class Finding:
    rule: str
    message: str
    path: str | None = None
    line: int | None = None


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


def options(arguments: Sequence[str], prefix: str) -> FrozenList[str]:
    return FrozenList(
        argument.removeprefix(prefix)
        for argument in arguments
        if argument.startswith(prefix)
    )


def option(arguments: Sequence[str], prefix: str) -> str:
    return next(iter(options(arguments, prefix)), "")


def required[K, V](mapping: Mapping[K, V], key: K) -> V:
    missing = object()
    value = mapping.get(key, missing)
    if value is missing:
        raise KeyError(key)
    return cast("V", value)


def text(texts: Mapping[str, str], path: str) -> str:
    return texts.get(path, "")


def operands(arguments: Sequence[str]) -> FrozenList[str]:
    return FrozenList(
        argument for argument in arguments if not argument.startswith("--")
    )
