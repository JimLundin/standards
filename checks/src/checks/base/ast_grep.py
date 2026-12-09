from collections import Counter
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Final, NotRequired, TypedDict, final
lazy from collections.abc import Container, Sequence

from standards_runtime.ordered import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)

from checks.base.schema import JsonValue, Records, Schema, Wanted, accepted
from checks.base.stale import Finding as Evidence
from checks.base.stale import reported, stale_exceptions
from checks.base.values import Finding, Outcome, matches, posix, required
lazy from checks.base.exceptions import Exceptions


@final
@dataclass(frozen=True, slots=True)
class Position:
    line: int
    column: int


@final
@dataclass(frozen=True, slots=True)
class Span:
    start: Position


@final
@dataclass(frozen=True, slots=True)
class Metadata:
    min_file_count: int = 0


class AstGrepRecord(TypedDict, extra_items=JsonValue):
    file: str
    range: Span
    ruleId: str
    message: str
    note: NotRequired[str | None]
    severity: NotRequired[str]
    replacement: NotRequired[str]
    metadata: NotRequired[Metadata]


@final
@dataclass(frozen=True, slots=True)
class Match:
    path: str
    line: int
    column: int
    rule: str
    message: str
    min_file_count: int = 0


@final
@dataclass(frozen=True, slots=True)
class Scanned:
    report: str
    files: FrozenList[str]
    rules: FrozenOrderedSet[str] = field(default_factory=FrozenOrderedSet)


AST_GREP_RECORD: Final[Schema[AstGrepRecord]] = Schema("AstGrepRecord")
CONFIGS: Final = FrozenOrderedSet(("sgconfig.yml", "sgconfig.yaml"))


@final
@dataclass(frozen=True, slots=True)
class Rules:
    configs: FrozenOrderedDict[str, str]
    reads: FrozenOrderedDict[str, FrozenList[str]]


def case_of(rule: PurePosixPath) -> str:
    return (rule.parent.parent / "tests" / f"{rule.stem}-test.yml").as_posix()


def is_rule(path: PurePosixPath, *, folders: Container[PurePosixPath]) -> bool:
    return (
        path.suffix == ".yml"
        and path.parent.name == "rules"
        and path.parent.parent in folders
    )


def rules(paths: Sequence[str]) -> Rules:
    pure = FrozenList(PurePosixPath(path) for path in paths)
    folders = FrozenOrderedDict(
        (path.parent, path.as_posix()) for path in pure if path.name in CONFIGS
    )
    found = FrozenList(
        (path, required(folders, key=path.parent.parent))
        for path in pure
        if is_rule(path, folders=folders)
    )
    cases = FrozenOrderedDict((rule, case_of(rule)) for rule, _ in found)
    named = FrozenOrderedSet((
        *(rule.as_posix() for rule, _ in found),
        *cases.values(),
    ))
    shared = FrozenOrderedDict(
        (
            config,
            FrozenList(
                path.as_posix()
                for path in pure
                if path.as_posix() not in named and path.is_relative_to(folder)
            ),
        )
        for folder, config in folders.items()
    )
    present = FrozenOrderedSet(paths)
    return Rules(
        FrozenOrderedDict((rule.as_posix(), config) for rule, config in found),
        FrozenOrderedDict(
            (
                rule.as_posix(),
                FrozenList((
                    *(
                        case
                        for case in (required(cases, key=rule),)
                        if case in present
                    ),
                    *required(shared, key=config),
                )),
            )
            for rule, config in found
        ),
    )


def fixed(message: str, *, note: str | None) -> str:
    return f"{message}; fix: {note}" if note else message


def parse_match(record: AstGrepRecord) -> Match:
    start = record.get("range").start
    return Match(
        posix(record.get("file")),
        start.line + 1,
        start.column,
        record.get("ruleId"),
        fixed(record.get("message"), note=record.get("note")),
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


def parsed(report: str, *, records: Records) -> FrozenList[Match]:
    return FrozenList(
        parse_match(
            accepted(
                records,
                schema=AST_GREP_RECORD,
                source=line,
                origin=f"ast-grep line {number}",
            )
        )
        for number, line in numbered(report)
    )


def at_threshold(found: Sequence[Match]) -> FrozenList[Match]:
    in_file = FrozenOrderedDict[tuple[str, str], int](
        Counter((match.rule, match.path) for match in found)
    )
    return FrozenList(
        sorted(
            (
                match
                for match in found
                if required(in_file, key=(match.rule, match.path))
                >= match.min_file_count
            ),
            key=lambda match: (match.path, match.line, match.column),
        )
    )


def run(
    scanned: Scanned, *, exceptions: Exceptions, records: Records
) -> Outcome:
    found = at_threshold(parsed(scanned.report, records=records))
    stale = stale_exceptions(
        FrozenList(
            entry
            for entry in exceptions.entries
            if entry.rule in scanned.rules
            and any(matches(path, glob=entry.path) for path in scanned.files)
        ),
        found=FrozenList(Evidence(match.path, match.rule) for match in found),
    )
    return reported(
        FrozenList(
            Finding(match.rule, match.message, match.path, match.line)
            for match in found
            if not exceptions.covers(match.rule, path=match.path)
        ),
        stale=stale,
    )
