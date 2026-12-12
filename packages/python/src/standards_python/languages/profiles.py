from collections.abc import Mapping, Sequence
from itertools import groupby
from pathlib import Path
from typing import NotRequired, TypedDict
lazy from collections.abc import Iterator

from checks.plan.skills import Linter, Profile
from checks.runtime.package import Teaching
from std.collections import FrozenList
from std.decode import decode_toml
from std.result import Ok


class Banned(TypedDict):
    msg: str


TidyImports = TypedDict(
    "TidyImports", {"banned-api": NotRequired[Mapping[str, Banned]]}
)
Pylint = TypedDict("Pylint", {"max-statements": NotRequired[int]})
RuffLint = TypedDict(
    "RuffLint",
    {
        "select": NotRequired[Sequence[str]],
        "ignore": NotRequired[Sequence[str]],
        "pylint": NotRequired[Pylint],
        "flake8-tidy-imports": NotRequired[TidyImports],
    },
)
Ruff = TypedDict(
    "Ruff", {"line-length": NotRequired[int], "lint": NotRequired[RuffLint]}
)


class Basedpyright(TypedDict):
    typeCheckingMode: NotRequired[str]


class Tools(TypedDict):
    ruff: NotRequired[Ruff]
    basedpyright: NotRequired[Basedpyright]


class Profiled(TypedDict):
    tool: NotRequired[Tools]


def message_of(item: tuple[str, Banned]) -> str:
    _, banned = item
    return banned["msg"]


def banned_lines(banned: Mapping[str, Banned]) -> Iterator[str]:
    ordered = sorted(banned.items(), key=message_of)
    for message, members in groupby(ordered, key=message_of):
        names = ", ".join(f"`{name}`" for name, _ in members)
        yield f"Not {names}: {message}."


def ruff_lines(ruff: Ruff) -> Iterator[str]:
    if (length := ruff.get("line-length")) is not None:
        yield f"Lines hold at most {length} characters."
    lint = ruff.get("lint", RuffLint())
    if "ALL" in lint.get("select", ()):
        ignored = ", ".join(f"`{rule}`" for rule in lint.get("ignore", ()))
        yield f"Every ruff rule is on, except {ignored}."
    pylint = lint.get("pylint", Pylint())
    if (statements := pylint.get("max-statements")) is not None:
        yield f"A function holds at most {statements} statements."
    tidy = lint.get("flake8-tidy-imports", TidyImports())
    yield from banned_lines(tidy.get("banned-api", {}))


def profiles(text: str) -> FrozenList[Profile]:
    match decode_toml(text, schema=Profiled):
        case Ok(found):
            tools = found.get("tool", Tools())
        case _:
            return FrozenList()
    mode = tools.get("basedpyright", Basedpyright()).get("typeCheckingMode")
    return FrozenList((
        Profile(
            tool=Linter.RUFF,
            summary=FrozenList(ruff_lines(tools.get("ruff", Ruff()))),
        ),
        *(
            (
                Profile(
                    tool=Linter.BASEDPYRIGHT,
                    summary=FrozenList((
                        f"basedpyright checks in `{mode}` mode.",
                    )),
                ),
            )
            if mode is not None
            else ()
        ),
    ))


def teaching(home: str, *, configs: Sequence[str], profile: str) -> Teaching:
    path = Path(home, profile)
    return Teaching(
        configs=FrozenList(Path(home, config).as_posix() for config in configs),
        profiles=profiles(path.read_bytes().decode()),
        sources=FrozenList((path.as_posix(),)),
    )
