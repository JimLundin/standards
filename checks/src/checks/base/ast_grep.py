from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import PurePosixPath
from typing import Final, NotRequired, TypedDict, final
lazy from collections.abc import Container, Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.schema import (
    InvalidInputError,
    JsonValue,
    Records,
    Schema,
    Wanted,
    accepted,
)
from checks.base.stale import Finding as Evidence
from checks.base.stale import reported, stale_exceptions
from checks.base.values import Finding, Outcome, matches, posix, required
lazy from checks.base.exceptions import Exceptions


@final
@dataclass(frozen=True, slots=True, order=True)
class Position:
    line: int
    column: int


@final
@dataclass(frozen=True, slots=True)
class Span:
    start: Position
    end: Position


@final
@dataclass(frozen=True, slots=True)
class Captured:
    text: str


@final
@dataclass(frozen=True, slots=True)
class Metadata:
    min_file_count: int = 0


class Bound(TypedDict, extra_items=JsonValue):
    NAME: NotRequired[Captured]


@final
@dataclass(frozen=True, slots=True)
class Captures:
    single: Bound


class AstGrepRecord(TypedDict, extra_items=JsonValue):
    file: str
    range: Span
    ruleId: str
    message: str
    metaVariables: NotRequired[Captures]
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
    item: str = ""


@final
@dataclass(frozen=True, slots=True)
class Item:
    path: str
    span: Span
    name: str


@final
@dataclass(frozen=True, slots=True)
class Scanned:
    report: str
    files: FrozenList[str]
    rules: FrozenOrderedSet[str] = field(default_factory=FrozenOrderedSet)
    items: str = ""


AST_GREP_RECORD: Final[Schema[AstGrepRecord]] = Schema("AstGrepRecord")
ITEM: Final = "item"
WITHOUT_ITEMS: Final = FrozenList((f"--off={ITEM}",))
ONLY_ITEMS: Final = FrozenList(("--filter", f"^{ITEM}$"))
CONFIGS: Final = FrozenOrderedSet(("sgconfig.yml", "sgconfig.yaml"))


@final
@dataclass(frozen=True, slots=True)
class Rules:
    configs: FrozenOrderedDict[str, str]
    reads: FrozenOrderedDict[str, FrozenList[str]]


def case_of(rule: PurePosixPath) -> str:
    return (rule.parent.parent / "tests" / f"{rule.stem}-test.yml").as_posix()


def is_rule(path: PurePosixPath, folders: Container[PurePosixPath]) -> bool:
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
        (path, required(folders, path.parent.parent))
        for path in pure
        if is_rule(path, folders)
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
                        for case in (required(cases, rule),)
                        if case in present
                    ),
                    *required(shared, config),
                )),
            )
            for rule, config in found
        ),
    )


def fixed(message: str, note: str | None) -> str:
    return f"{message}; fix: {note}" if note else message


def parse_match(record: AstGrepRecord) -> Match:
    start = counted(record.get("range").start)
    return Match(
        posix(record.get("file")),
        start.line,
        start.column,
        record.get("ruleId"),
        fixed(record.get("message"), record.get("note")),
        record.get("metadata", Metadata()).min_file_count,
    )


def named_files(
    files: Sequence[str], exceptions: Exceptions
) -> FrozenList[str]:
    return FrozenList(
        path
        for path in files
        if any(
            entry.names and matches(path, entry.path)
            for entry in exceptions.entries
        )
    )


@final
class UnnamedItemError(InvalidInputError):
    def __init__(self, origin: str) -> None:
        super().__init__("the item binds no $NAME", origin)


def counted(position: Position) -> Position:
    return Position(position.line + 1, position.column)


def parse_item(record: AstGrepRecord, origin: str) -> Item:
    span = record.get("range")
    match record.get("metaVariables", Captures(Bound())).single:
        case {"NAME": Captured(text=name)}:
            return Item(
                posix(record.get("file")),
                Span(counted(span.start), counted(span.end)),
                name,
            )
        case _:
            raise UnnamedItemError(origin)


def item_at(records: Records, number: int, line: str) -> Item:
    origin = f"item line {number}"
    return parse_item(accepted(records, AST_GREP_RECORD, line, origin), origin)


def items_of(report: str, records: Records) -> FrozenList[Item]:
    return FrozenList(
        sorted(
            (
                item_at(records, number, line)
                for number, line in numbered(report)
            ),
            key=lambda item: (item.path, item.span.start),
        )
    )


def item_name(match: Match, items: Sequence[Item]) -> str:
    start = Position(match.line, match.column)
    return ".".join(
        item.name
        for item in items
        if item.path == match.path and item.span.start <= start <= item.span.end
    )


def numbered(report: str) -> FrozenList[tuple[int, str]]:
    return FrozenList(
        (number, line)
        for number, line in enumerate(report.splitlines(), 1)
        if line.strip()
    )


def wanted(report: str, items: str = "") -> FrozenList[Wanted]:
    return FrozenList(
        Wanted(AST_GREP_RECORD, line)
        for _, line in (*numbered(report), *numbered(items))
    )


def parsed(report: str, records: Records) -> FrozenList[Match]:
    return FrozenList(
        parse_match(
            accepted(records, AST_GREP_RECORD, line, f"ast-grep line {number}")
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
                if required(in_file, (match.rule, match.path))
                >= match.min_file_count
            ),
            key=lambda match: (match.path, match.line, match.column),
        )
    )


def named(report: str, items: str, records: Records) -> FrozenList[Match]:
    listed = items_of(items, records)
    return FrozenList(
        replace(match, item=item_name(match, listed))
        for match in at_threshold(parsed(report, records))
    )


def run(scanned: Scanned, exceptions: Exceptions, records: Records) -> Outcome:
    found = named(scanned.report, scanned.items, records)
    stale = stale_exceptions(
        FrozenList(
            entry
            for entry in exceptions.entries
            if entry.rule in scanned.rules
            and any(matches(path, entry.path) for path in scanned.files)
        ),
        FrozenList(
            Evidence(match.path, match.rule, match.item) for match in found
        ),
    )
    return reported(
        FrozenList(
            Finding(match.rule, match.message, match.path, match.line)
            for match in found
            if not exceptions.covers(match.rule, match.path, match.item)
        ),
        stale,
    )
