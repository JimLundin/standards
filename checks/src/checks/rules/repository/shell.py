from dataclasses import dataclass
from enum import StrEnum, auto
from typing import Final, final
lazy from collections.abc import Sequence

from ordered.types import FrozenList, FrozenOrderedSet

from checks.base.exceptions import SHELL, Exceptions, Issue
from checks.base.schema import Malformed
from checks.base.stale import Finding, reported, stale_exceptions
from checks.base.values import Finding as Reported
from checks.base.values import Outcome

LIMIT: Final = 2
SHARE: Final = 0.25
FLOOR: Final = 20
SHARED: Final = "the shell makes"
MOVE: Final = (
    "; fix: move the decisions into pure functions of the core and call them"
    " from the shell, or, if it can't apply, a `shell` exception with its"
    " reason"
)
UNMEASURED: Final = "cannot be measured"
MEASURE_EXCEPTION: Final = (
    "or, if it can't apply, a `shell` exception with its reason"
)
SHELL_SHARE: Final = "shell-share"


class Role(StrEnum):
    SHELL_FUNCTION = auto()
    COMPONENT = auto()


def described(role: Role) -> str:
    match role:
        case Role.SHELL_FUNCTION:
            return "the shell function"
        case Role.COMPONENT:
            return "the component"


@final
@dataclass(frozen=True, slots=True)
class Function:
    path: str
    line: int
    name: str
    decisions: int
    in_shell: bool
    role: Role


@final
@dataclass(frozen=True, slots=True)
class Failure:
    path: str
    error: str
    fix: str


def functions(items: Sequence[Function | Failure]) -> FrozenList[Function]:
    return FrozenList(item for item in items if isinstance(item, Function))


def failures(items: Sequence[Function | Failure]) -> FrozenList[Failure]:
    return FrozenList(item for item in items if isinstance(item, Failure))


def shell_functions(items: Sequence[Function]) -> FrozenList[Function]:
    return FrozenList(item for item in items if item.in_shell)


def decisions(items: Sequence[Function]) -> int:
    return sum(item.decisions for item in items)


def complex_functions(
    items: Sequence[Function | Failure],
) -> FrozenList[Function]:
    return FrozenList(
        item
        for item in shell_functions(functions(items))
        if item.decisions > LIMIT
    )


def findings(
    items: Sequence[Function | Failure], exceptions: Exceptions
) -> FrozenList[Reported]:
    unmeasured = FrozenList(
        Reported(
            SHELL,
            f"{UNMEASURED}: {item.error}; fix: {item.fix}, {MEASURE_EXCEPTION}",
            item.path,
        )
        for item in failures(items)
        if not exceptions.covers(SHELL, item.path)
    )
    over_limit = FrozenList(
        Reported(
            SHELL,
            f"{described(item.role)} `{item.name}` makes {item.decisions} decisions (limit {LIMIT}){MOVE}",
            item.path,
            item.line,
        )
        for item in complex_functions(items)
        if not exceptions.covers(SHELL, item.path)
    )
    return unmeasured + over_limit


def excessive_share(items: Sequence[Function]) -> bool:
    total = decisions(items)
    return total >= FLOOR and decisions(shell_functions(items)) > SHARE * total


def share_findings(
    items: Sequence[Function], exceptions: Exceptions, manifest: str
) -> FrozenList[Reported]:
    total = decisions(items)
    shell = decisions(shell_functions(items))
    return FrozenList(
        (
            Reported(
                SHELL_SHARE,
                f"{SHARED} {shell} of {total} decisions (limit {SHARE:.0%}){MOVE}",
                manifest,
            ),
        )
        if excessive_share(items) and not exceptions.covers(SHELL, manifest)
        else ()
    )


def shell_files(items: Sequence[Function]) -> FrozenList[str]:
    core = FrozenOrderedSet(item.path for item in items if not item.in_shell)
    return FrozenList(
        dict.fromkeys(
            item.path
            for item in items
            if item.in_shell and item.path not in core
        )
    )


def exclusions(
    listed: Sequence[str] | Malformed | None,
) -> FrozenList[str] | None:
    if listed is None:
        return FrozenList()
    if isinstance(listed, Malformed):
        return None
    return FrozenList(listed)


def passing(items: Sequence[Function]) -> str:
    if not shell_functions(items):
        return "no shell"
    shell = decisions(shell_functions(items))
    return f"shell makes {shell} of {decisions(items)} decisions"


def manifest_stale(
    items: Sequence[Function | Failure],
    exceptions: Exceptions,
    manifest: str,
    *,
    share: bool,
) -> FrozenList[Issue]:
    entries = FrozenList(
        entry
        for entry in exceptions.entries
        if entry.rule == SHELL and entry.covers(SHELL, manifest) == share
    )
    found = FrozenList(
        Finding(item.path, SHELL) for item in complex_functions(items)
    )
    unchecked = FrozenList(item.path for item in failures(items))
    if unchecked:
        unchecked += (manifest,)
    if excessive_share(functions(items)):
        found += (Finding(manifest, SHELL),)
    return stale_exceptions(entries, found, unchecked)


def manifest_share_run(
    items: Sequence[Function | Failure], exceptions: Exceptions, manifest: str
) -> Outcome:
    measured = functions(items)
    return reported(
        share_findings(measured, exceptions, manifest),
        manifest_stale(items, exceptions, manifest, share=True),
        passing(measured),
    )


def manifest_run(
    items: Sequence[Function | Failure], exceptions: Exceptions, manifest: str
) -> Outcome:
    return reported(
        findings(items, exceptions),
        manifest_stale(items, exceptions, manifest, share=False),
        passing(functions(items)),
    )
