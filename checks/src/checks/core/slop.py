from collections import Counter
from dataclasses import dataclass
from typing import TypedDict
lazy from collections.abc import Sequence

from ordered import FrozenList

from checks.core.decoding import DecodeError, decode_json
from checks.core.exceptions import EXCEPTIONS, SLOP, Exceptions, exceptions_in
from checks.core.python_source import Finding, describe, excepted
from checks.core.values import Inputs, Outcome, Request, posix, summarized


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


def matches(stdin: str, exceptions: Exceptions) -> FrozenList[Match]:
    parsed = (
        parse_match(line, number)
        for number, line in enumerate(stdin.splitlines(), 1)
        if line.strip()
    )
    return FrozenList(
        match
        for match in parsed
        if not excepted(match.path, match.finding, exceptions)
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


def run(_arguments: Sequence[str], inputs: Inputs) -> Outcome:
    found = matches(inputs.stdin, exceptions_in(inputs))
    return summarized(
        FrozenList(describe(m.path, m.finding) for m in at_threshold(found))
    )
