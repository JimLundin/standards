from pathlib import PurePosixPath
from typing import Protocol, final
lazy from collections.abc import Hashable, Mapping, Sequence

from std.collections import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from std.record import record

lazy from checks.base.values import Finding
lazy from checks.plan.reads import Keyed, Unit


@final
@record
class Untracked: ...


class Owner[S](Protocol):
    @staticmethod
    def __call__(
        path: PurePosixPath, /, *, line: int | None
    ) -> FrozenList[S] | Untracked: ...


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
    placed = FrozenList(
        (finding, holders(finding, owner=owner)) for finding in findings
    )
    held = FrozenList(
        (subject, finding)
        for finding, place in placed
        if not isinstance(place, Unplaced)
        for subject in place
    )
    return Attributed(
        failed=FrozenOrderedDict(
            (
                subject,
                FrozenList(each for owned, each in held if owned == subject),
            )
            for subject in FrozenOrderedSet(subject for subject, _ in held)
        ),
        unplaced=FrozenList(
            place for _, place in placed if isinstance(place, Unplaced)
        ),
    )


def passed[S: Hashable, K: Hashable](
    ran: Sequence[Keyed[S, K]],
    *,
    after: Mapping[Unit[S], K],
    attributed: Attributed[S],
) -> FrozenList[Keyed[S, K]]:
    subjects = FrozenOrderedSet(keyed.unit.subject for keyed in ran)
    if attributed.unplaced or any(
        subject not in subjects for subject in attributed.failed
    ):
        return FrozenList()
    return FrozenList(
        keyed
        for keyed in ran
        if keyed.unit.subject not in attributed.failed
        and after.get(keyed.unit) == keyed.key
    )
