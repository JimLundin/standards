from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NotRequired, TypedDict
lazy from collections.abc import Iterator

from checks.plan.skills import Linter, Profile
from checks.runtime.package import Teaching
from std.collections import FrozenList, FrozenOrderedSet
from std.decode import decode_toml
from std.result import Ok


class Grouped(TypedDict):
    level: str


type Level = str | Grouped


class Lints(TypedDict):
    clippy: NotRequired[Mapping[str, Level]]


class Fragment(TypedDict):
    lints: NotRequired[Lints]


class Disallowed(TypedDict):
    path: str
    reason: str


Clippy = TypedDict(
    "Clippy",
    {
        "disallowed-types": NotRequired[Sequence[Disallowed]],
        "disallowed-macros": NotRequired[Sequence[Disallowed]],
        "disallowed-methods": NotRequired[Sequence[Disallowed]],
    },
    extra_items=int | bool,
)
DISALLOWED = ("disallowed-types", "disallowed-macros", "disallowed-methods")
LEVELS = ("forbid", "deny", "warn", "allow")


def level_of(level: Level) -> str:
    match level:
        case str():
            return level
        case _:
            return level["level"]


def named(lints: Sequence[str]) -> str:
    return ", ".join(f"`{lint}`" for lint in lints)


def lint_lines(lints: Mapping[str, Level]) -> Iterator[str]:
    for level in LEVELS:
        groups = FrozenList(
            name
            for name, given in lints.items()
            if isinstance(given, dict) and level_of(given) == level
        )
        single = FrozenList(
            name for name, given in lints.items() if given == level
        )
        if groups:
            yield f"Clippy sets the {named(groups)} groups to {level}."
        if single:
            yield f"Clippy sets {named(single)} to {level}."


def disallowed_lines(entries: Sequence[Disallowed]) -> Iterator[str]:
    reasons = FrozenOrderedSet(entry["reason"] for entry in entries)
    for reason in sorted(reasons):
        paths = FrozenList(
            entry["path"] for entry in entries if entry["reason"] == reason
        )
        yield f"Not {named(paths)}: {reason}."


def clippy_lines(clippy: Clippy) -> Iterator[str]:
    yield from (
        f"`{name}` is `{value}`."
        for name, value in clippy.items()
        if name not in DISALLOWED and isinstance(value, int | bool)
    )
    yield from disallowed_lines(clippy.get("disallowed-types", ()))
    yield from disallowed_lines(clippy.get("disallowed-macros", ()))
    yield from disallowed_lines(clippy.get("disallowed-methods", ()))


def profile(fragment: str, *, clippy: str) -> Profile:
    match decode_toml(fragment, schema=Fragment):
        case Ok(found):
            lints = found.get("lints", Lints()).get("clippy", {})
        case _:
            lints = {}
    match decode_toml(clippy, schema=Clippy):
        case Ok(configured):
            settings = configured
        case _:
            settings = Clippy()
    return Profile(
        tool=Linter.CLIPPY,
        summary=FrozenList((*lint_lines(lints), *clippy_lines(settings))),
    )


def text_of(path: Path) -> str:
    return path.read_bytes().decode() if path.is_file() else ""


def teaching(
    standards: str, *, configs: Sequence[str], fragment: str, clippy: str
) -> Teaching:
    lints = Path(standards, fragment)
    settings = Path(standards, clippy)
    return Teaching(
        configs=FrozenList(
            Path(standards, config).as_posix() for config in configs
        ),
        profiles=FrozenList((
            profile(text_of(lints), clippy=text_of(settings)),
        )),
        sources=FrozenList((lints.as_posix(), settings.as_posix())),
    )
