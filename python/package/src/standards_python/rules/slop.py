from collections import Counter
from dataclasses import dataclass
from typing import TypedDict
lazy from collections.abc import Sequence

from checks.base.exceptions import SLOP, Exceptions
from checks.base.schema import Records, Schema, Wanted, accepted
from checks.base.stale import Finding as ExceptionFinding
from checks.base.values import Outcome, posix, required
from ordered.types import FrozenList

from standards_python.rules.python_source import (
    Finding,
    concluded,
    excepted,
    stale_found,
)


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
    metadata: Metadata


@dataclass(frozen=True, slots=True)
class Match:
    path: str
    finding: Finding
    min_file_count: int


AST_GREP_RECORD: Schema[AstGrepRecord] = Schema("AstGrepRecord")


def parse_match(record: AstGrepRecord) -> Match:
    start = record.get("range").start
    finding = Finding(
        start.line + 1,
        start.column,
        SLOP,
        record.get("message"),
        scope=record.get("ruleId"),
    )
    return Match(
        posix(record.get("file")),
        finding,
        record.get("metadata").min_file_count,
    )


def numbered(stdin: str) -> FrozenList[tuple[int, str]]:
    return FrozenList(
        (number, line)
        for number, line in enumerate(stdin.splitlines(), 1)
        if line.strip()
    )


def wanted(report: str) -> FrozenList[Wanted]:
    return FrozenList(
        Wanted(AST_GREP_RECORD, line) for _, line in numbered(report)
    )


def matches(stdin: str, records: Records) -> FrozenList[Match]:
    return FrozenList(
        parse_match(
            accepted(records, AST_GREP_RECORD, line, f"ast-grep line {number}")
        )
        for number, line in numbered(stdin)
    )


def at_threshold(found: Sequence[Match]) -> FrozenList[Match]:
    in_file = Counter((match.finding.scope, match.path) for match in found)
    return FrozenList(
        sorted(
            (
                match
                for match in found
                if required(in_file, (match.finding.scope, match.path))
                >= match.min_file_count
            ),
            key=lambda match: (
                match.path,
                match.finding.line,
                match.finding.column,
            ),
        )
    )


def run(
    report: str, files: Sequence[str], exceptions: Exceptions, records: Records
) -> Outcome:
    found = at_threshold(matches(report, records))
    evidence = FrozenList(
        ExceptionFinding(match.path, match.finding.key()) for match in found
    )
    return concluded(
        SLOP,
        FrozenList(
            (match.path, match.finding)
            for match in found
            if not excepted(match.path, match.finding, exceptions)
        ),
        stale_found(SLOP, files, exceptions, evidence),
    )
