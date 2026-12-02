from collections import Counter
from dataclasses import dataclass
from typing import TypedDict
lazy from collections.abc import Sequence

from ordered import FrozenList

from checks.base.decoding import DecodeError, decode_json
from checks.base.exceptions import EXCEPTIONS, SLOP, exceptions_in
from checks.base.stale import Finding as ExceptionFinding
from checks.base.values import Inputs, Outcome, Request, posix, summarized
from checks.rules.python.python_source import (
    Finding,
    describe,
    excepted,
    stale_lines,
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


def parse_match(line: str, number: int) -> Match:
    try:
        record = decode_json(line, AstGrepRecord)
    except DecodeError as error:
        message = f"ast-grep line {number}: {error}"
        raise DecodeError(message) from None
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


def matches(stdin: str) -> FrozenList[Match]:
    return FrozenList(
        parse_match(line, number)
        for number, line in enumerate(stdin.splitlines(), 1)
        if line.strip()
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


def request(_arguments: Sequence[str], _inputs: Inputs) -> Request:
    return Request(FrozenList((EXCEPTIONS,)), stdin=True)


def run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    exceptions = exceptions_in(inputs)
    found = at_threshold(matches(inputs.stdin))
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
