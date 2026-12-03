import re
from dataclasses import dataclass, field
from functools import reduce
from pathlib import PurePosixPath
from typing import cast
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict

DRIVE = re.compile(r"[A-Za-z]:/")


@dataclass(frozen=True, slots=True)
class Malformed:
    message: str


@dataclass(frozen=True, slots=True)
class Schema[T]:
    name: str
    form: str = "json"


@dataclass(frozen=True, slots=True)
class Wanted:
    schema: Schema[object]
    text: str


@dataclass(frozen=True, slots=True)
class Document:
    path: str
    schema: Schema[object]


type Records = FrozenOrderedDict[Wanted, object]


@dataclass(frozen=True, slots=True)
class Inputs:
    texts: FrozenOrderedDict[str, str] = field(
        default_factory=FrozenOrderedDict
    )
    stdin: str = ""
    cwd: str = ""
    records: Records = field(default_factory=FrozenOrderedDict)


@dataclass(frozen=True, slots=True)
class Request:
    paths: FrozenList[str] = field(default_factory=FrozenList)
    stdin: bool = False
    documents: FrozenList[Document] = field(default_factory=FrozenList)
    wanted: FrozenList[Wanted] = field(default_factory=FrozenList)


@dataclass(frozen=True, slots=True)
class Outcome:
    lines: FrozenList[str] = field(default_factory=FrozenList)
    status: int = 0
    writes: FrozenOrderedDict[str, str] = field(
        default_factory=FrozenOrderedDict
    )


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


class InvalidInputError(ValueError):
    def __init__(self, detail: str, origin: str = "") -> None:
        super().__init__(f"{origin}: {detail}" if origin else detail)


def decoded[T](
    records: Records, schema: Schema[T], source: str
) -> T | Malformed:
    return cast("T | Malformed", required(records, Wanted(schema, source)))


def recorded[T](
    inputs: Inputs, schema: Schema[T], path: str
) -> T | Malformed | None:
    if path in inputs.texts:
        return decoded(inputs.records, schema, required(inputs.texts, path))
    return None


def sought(inputs: Inputs, schema: Schema[object], path: str) -> Wanted:
    return Wanted(schema, text(inputs.texts, path))


def accepted[T](
    records: Records, schema: Schema[T], source: str, origin: str = ""
) -> T:
    record = decoded(records, schema, source)
    if isinstance(record, Malformed):
        raise InvalidInputError(record.message, origin)
    return record
