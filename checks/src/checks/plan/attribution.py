from pathlib import PurePosixPath
from typing import Protocol, final
lazy from collections.abc import Hashable, Mapping, Sequence

from std.collections import FrozenList, FrozenOrderedDict
from std.record import record

lazy from checks.base.values import Finding


@final
@record
class Untracked: ...


class Owner[S](Protocol):
    def __call__(
        self, path: PurePosixPath, /, *, line: int | None
    ) -> FrozenList[S] | Untracked: ...


class Placed[S](Protocol):
    @property
    def subject(self) -> S: ...


class Keyed[U, K](Protocol):
    @property
    def unit(self) -> U: ...

    @property
    def key(self) -> K: ...


@final
@record
class Unplaced:
    finding: Finding


@final
@record
class Attributed[S: Hashable]:
    failed: FrozenOrderedDict[S, FrozenList[Finding]]
    unplaced: FrozenList[Unplaced]


def holders[S](
    finding: Finding, *, owner: Owner[S]
) -> FrozenList[S] | Unplaced:
    if finding.path is None:
        return Unplaced(finding=finding)
    match owner(finding.path, line=finding.line):
        case Untracked() | FrozenList(()):
            return Unplaced(finding=finding)
        case subjects:
            return subjects


def attributed[S: Hashable](
    findings: Sequence[Finding], *, owner: Owner[S]
) -> Attributed[S]:
    failed: dict[S, list[Finding]] = {}
    unplaced: list[Unplaced] = []
    for finding in findings:
        match holders(finding, owner=owner):
            case Unplaced() as nowhere:
                unplaced.append(nowhere)
            case subjects:
                for subject in subjects:
                    failed.setdefault(subject, []).append(finding)
    return Attributed(
        failed=FrozenOrderedDict({
            subject: FrozenList(held) for subject, held in failed.items()
        }),
        unplaced=FrozenList(unplaced),
    )


def passed[R: Keyed[Placed[Hashable], Hashable], U, K, S: Hashable](
    ran: Sequence[R], *, after: Mapping[U, K], attributed: Attributed[S]
) -> FrozenList[R]:
    if attributed.unplaced:
        return FrozenList()
    return FrozenList(
        keyed
        for keyed in ran
        if keyed.unit.subject not in attributed.failed
        and (keyed.unit, keyed.key) in after.items()
    )
