from pathlib import Path

from checks.plan.skills import Linter, Profile
from checks.runtime.package import Teaching
from std.collections import FrozenList
from std.result import Ok
lazy from collections.abc import Iterator, Sequence

from standards_python.languages.payloads import decode_pyproject
lazy from standards_python.rules.pyproject import Basedpyright, Ruff


def listed(names: Sequence[str]) -> str:
    return ", ".join(f"`{name}`" for name in names)


def ruff_lines(ruff: Ruff) -> Iterator[str]:
    lint = ruff.lint
    if "ALL" in lint.select:
        yield f"Every ruff rule is on, except {listed(lint.ignore)}."
    yield from (
        f"`pylint.{name}` is {limit}."
        for name, limit in lint.pylint_limits.items()
    )
    if lint.banned_apis:
        yield f"These APIs are banned: {listed(lint.banned_apis)}."


def checker_lines(checker: Basedpyright) -> Iterator[str]:
    if checker.type_checking_mode is not None:
        yield f"basedpyright checks in `{checker.type_checking_mode}` mode."


def profiles(text: str) -> FrozenList[Profile]:
    match decode_pyproject(text):
        case Ok(found):
            tools = found.tools
        case _:
            return FrozenList()
    return FrozenList(
        profile
        for profile in (
            Profile(
                tool=Linter.RUFF,
                summary=FrozenList(ruff_lines(tools.ruff or Ruff())),
            ),
            Profile(
                tool=Linter.BASEDPYRIGHT,
                summary=FrozenList(
                    checker_lines(tools.basedpyright or Basedpyright())
                ),
            ),
        )
        if profile.summary
    )


def teaching(home: str, *, configs: Sequence[str], profile: str) -> Teaching:
    path = Path(home, profile)
    return Teaching(
        configs=FrozenList(Path(home, config).as_posix() for config in configs),
        profiles=profiles(path.read_bytes().decode()),
        sources=FrozenList((path.as_posix(),)),
    )
