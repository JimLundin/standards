from collections import Counter
from dataclasses import dataclass
from typing import TypedDict
lazy from collections.abc import Iterator, Sequence

from ordered.types import FrozenList

from checks.core.exceptions import (
    EXCEPTIONS,
    EXCEPTIONS_FILE,
    SLOP,
    exceptions_in,
)
from checks.core.python_source import Finding, describe, excepted, stale_lines
from checks.core.stale import Finding as ExceptionFinding
from checks.core.values import (
    Inputs,
    Outcome,
    Records,
    Request,
    Schema,
    Wanted,
    accepted,
    posix,
    summarized,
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


def numbered(stdin: str) -> Iterator[tuple[int, str]]:
    return (
        (number, line)
        for number, line in enumerate(stdin.splitlines(), 1)
        if line.strip()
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
                if in_file.get((match.finding.scope, match.path), 0)
                >= match.min_file_count
            ),
            key=lambda match: (
                match.path,
                match.finding.line,
                match.finding.column,
            ),
        )
    )


def request(_arguments: Sequence[str], inputs: Inputs) -> Request:
    return Request(
        FrozenList((EXCEPTIONS,)),
        stdin=True,
        documents=FrozenList((EXCEPTIONS_FILE,)),
        wanted=FrozenList(
            Wanted(AST_GREP_RECORD, line) for _, line in numbered(inputs.stdin)
        ),
    )


def run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    exceptions = exceptions_in(inputs)
    found = at_threshold(matches(inputs.stdin, inputs.records))
    evidence = FrozenList(
        ExceptionFinding(match.path, match.finding.key()) for match in found
    )
    return summarized(
        FrozenList((
            *(
                describe(match.path, match.finding)
                for match in found
                if not excepted(match.path, match.finding, exceptions)
            ),
            *stale_lines(SLOP, arguments, exceptions, evidence),
        ))
    )
