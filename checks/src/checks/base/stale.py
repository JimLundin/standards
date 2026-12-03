from dataclasses import dataclass
lazy from collections.abc import Iterator, Sequence

from ordered.types import FrozenList, FrozenOrderedSet

from checks.base.exceptions import (
    EXCEPTIONS,
    ExceptionEntry,
    ExceptionKey,
    Issue,
)
from checks.base.values import matches


@dataclass(frozen=True, slots=True)
class Finding:
    path: str
    rule: ExceptionKey
    name: str = ""


def unmatched(entry: ExceptionEntry, found: Sequence[Finding]) -> Iterator[str]:
    covered = FrozenList(
        finding for finding in found if entry.covers(finding.rule, finding.path)
    )
    if entry.names:
        names = FrozenOrderedSet(finding.name for finding in covered)
        yield from (
            f"names `{name}`, which matches no finding; fix: remove the name"
            for name in entry.names
            if name not in names
        )
    elif not covered:
        yield "matches no finding; fix: remove the entry"


def stale_issues(
    entries: Sequence[ExceptionEntry],
    found: Sequence[Finding],
    unchecked: Sequence[str] = (),
) -> FrozenList[Issue]:
    return FrozenList(
        Issue(f"{EXCEPTIONS} ({entry.path}, {entry.rule_text()})", message)
        for entry in entries
        if not any(matches(path, entry.path) for path in unchecked)
        for message in unmatched(entry, found)
    )
