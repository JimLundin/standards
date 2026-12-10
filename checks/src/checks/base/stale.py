from dataclasses import replace
from typing import Final, final
lazy from collections.abc import Iterator, Sequence

from standards_runtime.collections import FrozenList, FrozenOrderedSet
from standards_runtime.records import record

from checks.base import values
from checks.base.exceptions import (
    EXCEPTIONS,
    ExceptionEntry,
    ExceptionKey,
    Issue,
)
from checks.base.values import Outcome, matches, summarized

STALE: Final = "stale-exception"


@final
@record
class Finding:
    path: str
    rule: ExceptionKey
    name: str = ""


def unmatched(
    entry: ExceptionEntry, *, found: Sequence[Finding]
) -> Iterator[str]:
    covered = FrozenList(
        finding
        for finding in found
        if entry.covers(finding.rule, path=finding.path, name=finding.name)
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


def stale_exceptions(
    entries: Sequence[ExceptionEntry],
    *,
    found: Sequence[Finding] = (),
    unchecked: Sequence[str] = (),
    rule: str | None = None,
) -> FrozenList[Issue]:
    return FrozenList(
        Issue(
            path=f"{EXCEPTIONS} ({written(entry)})",
            message=message,
            entry=written(entry),
        )
        for entry in entries
        if rule in {None, entry.rule}
        and not any(matches(path, glob=entry.path) for path in unchecked)
        for message in unmatched(entry, found=found)
    )


def written(entry: ExceptionEntry) -> str:
    return f"{entry.path}, {entry.rule}"


def stale_finding(issue: Issue) -> values.Finding:
    return values.Finding(
        rule=STALE, message=f"({issue.entry}) {issue.message}", path=EXCEPTIONS
    )


def issue_line(issue: Issue) -> str:
    return f"{issue.path}: {issue.message}"


def shown(finding: values.Finding) -> str:
    if finding.path is None:
        return finding.message
    if finding.line is None:
        return f"{finding.path}: {finding.message}"
    return f"{finding.path}:{finding.line}: {finding.message}"


def reported(
    found: Sequence[values.Finding],
    *,
    stale: Sequence[Issue] = (),
    passing: str = "All checks passed",
) -> Outcome:
    outcome = summarized(
        FrozenList((*map(shown, found), *map(issue_line, stale))),
        passing=passing,
    )
    return replace(
        outcome, findings=FrozenList((*found, *map(stale_finding, stale)))
    )
