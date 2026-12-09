from collections import Counter
from dataclasses import dataclass, field
from typing import NotRequired, TypedDict
lazy from collections.abc import Sequence

from ordered.types import FrozenList, FrozenOrderedSet

from checks.base.schema import Records, Schema, Wanted, accepted
from checks.base.stale import Finding as Evidence
from checks.base.stale import reported, stale_exceptions
from checks.base.values import Finding, Outcome, matches, posix, required
lazy from checks.base.exceptions import Exceptions


@dataclass(frozen=True, slots=True)
class Position:
    line: int
    column: int


@dataclass(frozen=True, slots=True)
class Span:
    start: Position


@dataclass(frozen=True, slots=True)
class Metadata:
    min_file_count: int = 0


class AstGrepRecord(TypedDict):
    file: str
    range: Span
    ruleId: str
    message: str
    note: NotRequired[str | None]
    severity: NotRequired[str]
    replacement: NotRequired[str]
    metadata: NotRequired[Metadata]


@dataclass(frozen=True, slots=True)
class Match:
    path: str
    line: int
    column: int
    rule_id: str
    message: str
    min_file_count: int = 0

    @property
    def rule(self) -> str:
        return self.rule_id


@dataclass(frozen=True, slots=True)
class Scanned:
    report: str
    files: FrozenList[str]
    rules: FrozenOrderedSet[str] = field(default_factory=FrozenOrderedSet)


AST_GREP_RECORD: Schema[AstGrepRecord] = Schema("AstGrepRecord")


def fixed(message: str, note: str | None) -> str:
    return f"{message}; fix: {note}" if note else message


def parse_match(record: AstGrepRecord) -> Match:
    start = record.get("range").start
    return Match(
        posix(record.get("file")),
        start.line + 1,
        start.column,
        record.get("ruleId"),
        fixed(record.get("message"), record.get("note")),
        record.get("metadata", Metadata()).min_file_count,
    )


def numbered(report: str) -> FrozenList[tuple[int, str]]:
    return FrozenList(
        (number, line)
        for number, line in enumerate(report.splitlines(), 1)
        if line.strip()
    )


def wanted(report: str) -> FrozenList[Wanted]:
    return FrozenList(
        Wanted(AST_GREP_RECORD, line) for _, line in numbered(report)
    )


def parsed(report: str, records: Records) -> FrozenList[Match]:
    return FrozenList(
        parse_match(
            accepted(records, AST_GREP_RECORD, line, f"ast-grep line {number}")
        )
        for number, line in numbered(report)
    )


def at_threshold(found: Sequence[Match]) -> FrozenList[Match]:
    in_file = Counter((match.rule_id, match.path) for match in found)
    return FrozenList(
        sorted(
            (
                match
                for match in found
                if required(in_file, (match.rule_id, match.path))
                >= match.min_file_count
            ),
            key=lambda match: (match.path, match.line, match.column),
        )
    )


def run(scanned: Scanned, exceptions: Exceptions, records: Records) -> Outcome:
    found = at_threshold(parsed(scanned.report, records))
    stale = stale_exceptions(
        FrozenList(
            entry
            for entry in exceptions.entries
            if entry.rule in scanned.rules
            and any(matches(path, entry.path) for path in scanned.files)
        ),
        FrozenList(Evidence(match.path, match.rule) for match in found),
    )
    return reported(
        FrozenList(
            Finding(match.rule, match.message, match.path, match.line)
            for match in found
            if not exceptions.covers(match.rule, match.path)
        ),
        stale,
    )
