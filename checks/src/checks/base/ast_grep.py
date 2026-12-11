from collections import Counter
from dataclasses import field, replace
from pathlib import PurePosixPath
from typing import Final, NotRequired, TypedDict, final
lazy from collections.abc import Sequence

from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.records import record
from standards_runtime.results import Err, Ok, Result, collected

from checks.base import values
from checks.base.items import UNNAMED, FindingItem, item_at
from checks.base.schema import (
    JsonValue,
    Malformed,
    Records,
    Schema,
    Wanted,
    decoded,
)
from checks.base.stale import Finding, reported, stale_exceptions
from checks.base.values import Outcome, matches, posix
lazy from checks.base.exceptions import Exceptions


@final
@record
class Position:
    line: int
    column: int


@final
@record
class Span:
    start: Position
    end: Position


@final
@record
class Captured:
    text: str


@final
@record
class Metadata:
    min_file_count: int = 0


class ItemBindings(TypedDict, extra_items=JsonValue):
    NAME: Captured


@final
@record
class ItemVariables:
    single: ItemBindings


class ItemRecord(TypedDict, extra_items=JsonValue):
    file: str
    range: Span
    metaVariables: ItemVariables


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
@record
class Match:
    path: str
    line: int
    column: int
    rule: str
    message: str
    item: FindingItem
    min_file_count: int = 0


@final
@record
class Item:
    path: str
    span: Span
    name: str


@final
@record
class Scanned:
    report: str
    files: FrozenList[str]
    rules: FrozenOrderedSet[str] = field(default_factory=FrozenOrderedSet)
    items: str = ""


AST_GREP_RECORD: Final[Schema[AstGrepRecord]] = Schema(name="AstGrepRecord")
ITEM_RECORD: Final[Schema[ItemRecord]] = Schema(name="ItemRecord")
ITEM: Final = "item"
WITHOUT_ITEMS: Final = FrozenList((f"--off={ITEM}",))
ONLY_ITEMS: Final = FrozenList(("--filter", f"^{ITEM}$"))
CONFIGS: Final = FrozenOrderedSet(("sgconfig.yml", "sgconfig.yaml"))


@final
@record
class Rules:
    configs: FrozenOrderedDict[str, str]
    reads: FrozenOrderedDict[str, FrozenList[str]]


def case_of(rule: PurePosixPath) -> str:
    return (rule.parent.parent / "tests" / f"{rule.stem}-test.yml").as_posix()


def is_rule(path: PurePosixPath, *, folder: PurePosixPath) -> bool:
    return (
        path.suffix == ".yml"
        and path.parent.name == "rules"
        and path.parent.parent == folder
    )


def rules(paths: Sequence[str]) -> Rules:
    pure = FrozenList(PurePosixPath(path) for path in paths)
    folders = FrozenOrderedDict(
        (path.parent, path.as_posix()) for path in pure if path.name in CONFIGS
    )
    found = FrozenList(
        (path, folder, config)
        for folder, config in folders.items()
        for path in pure
        if is_rule(path, folder=folder)
    )
    named = FrozenOrderedSet(
        text
        for rule, _, _ in found
        for text in (rule.as_posix(), case_of(rule))
    )
    shared = FrozenList(
        (
            folder,
            FrozenList(
                path.as_posix()
                for path in pure
                if path.as_posix() not in named and path.is_relative_to(folder)
            ),
        )
        for folder in folders
    )
    present = FrozenOrderedSet(paths)
    return Rules(
        configs=FrozenOrderedDict(
            (rule.as_posix(), config) for rule, _, config in found
        ),
        reads=FrozenOrderedDict(
            (
                rule.as_posix(),
                FrozenList((
                    *(case for case in (case_of(rule),) if case in present),
                    *files,
                )),
            )
            for folder, files in shared
            for rule, home, _ in found
            if home == folder
        ),
    )


def fixed(message: str, *, note: str | None) -> str:
    return f"{message}; fix: {note}" if note else message


def parse_match(record: AstGrepRecord) -> Match:
    start = one_based(record.get("range").start)
    return Match(
        path=posix(record.get("file")),
        line=start.line,
        column=start.column,
        rule=record.get("ruleId"),
        message=fixed(record.get("message"), note=record.get("note")),
        item=UNNAMED,
        min_file_count=record.get("metadata", Metadata()).min_file_count,
    )


def named_files(
    files: Sequence[str], *, exceptions: Exceptions
) -> FrozenList[str]:
    return FrozenList(
        path
        for path in files
        if any(
            entry.names and matches(path, glob=entry.path)
            for entry in exceptions.entries
        )
    )


def one_based(position: Position) -> Position:
    return Position(line=position.line + 1, column=position.column)


def ordered(position: Position) -> tuple[int, int]:
    return (position.line, position.column)


def parse_item(record: ItemRecord) -> Item:
    span = record.get("range")
    return Item(
        path=posix(record.get("file")),
        span=Span(start=one_based(span.start), end=one_based(span.end)),
        name=record.get("metaVariables").single.get("NAME").text,
    )


def items_of(
    report: str, *, records: Records
) -> Result[FrozenList[Item], Malformed]:
    found = collected(
        FrozenList(
            decoded(
                records,
                schema=ITEM_RECORD,
                source=line,
                origin=f"item line {number}",
            )
            for number, line in numbered(report)
        )
    )
    if isinstance(found, Err):
        return found
    return Ok(value=FrozenList(map(parse_item, found.value)))


def item_name(match: Match, *, items: Sequence[Item]) -> FindingItem:
    start = (match.line, match.column)
    return item_at(
        FrozenList(
            item.name
            for item in sorted(items, key=lambda item: ordered(item.span.start))
            if item.path == match.path
            and ordered(item.span.start) <= start <= ordered(item.span.end)
        )
    )


def numbered(report: str) -> FrozenList[tuple[int, str]]:
    return FrozenList(
        (number, line)
        for number, line in enumerate(report.splitlines(), 1)
        if line.strip()
    )


def wanted(report: str, *, items: str = "") -> FrozenList[Wanted]:
    return FrozenList((
        *(
            Wanted(schema=AST_GREP_RECORD, text=line)
            for _, line in numbered(report)
        ),
        *(Wanted(schema=ITEM_RECORD, text=line) for _, line in numbered(items)),
    ))


def parsed(
    report: str, *, records: Records
) -> Result[FrozenList[Match], Malformed]:
    found = collected(
        FrozenList(
            decoded(
                records,
                schema=AST_GREP_RECORD,
                source=line,
                origin=f"ast-grep line {number}",
            )
            for number, line in numbered(report)
        )
    )
    if isinstance(found, Err):
        return found
    return Ok(value=FrozenList(map(parse_match, found.value)))


def at_threshold(found: Sequence[Match]) -> FrozenList[Match]:
    in_file = FrozenOrderedDict[tuple[str, str], int](
        Counter((match.rule, match.path) for match in found)
    )
    return FrozenList(
        sorted(
            (
                match
                for match in found
                if in_file.get((match.rule, match.path), 0)
                >= match.min_file_count
            ),
            key=lambda match: (match.path, match.line, match.column),
        )
    )


def named(
    report: str, *, items: str, records: Records
) -> Result[FrozenList[Match], Malformed]:
    listed = items_of(items, records=records)
    if isinstance(listed, Err):
        return listed
    return located(report, items=listed.value, records=records)


def located(
    report: str, *, items: Sequence[Item], records: Records
) -> Result[FrozenList[Match], Malformed]:
    matched = parsed(report, records=records)
    if isinstance(matched, Err):
        return matched
    return Ok(
        value=FrozenList(
            replace(match, item=item_name(match, items=items))
            for match in at_threshold(matched.value)
        )
    )


def run(
    scanned: Scanned, *, exceptions: Exceptions, records: Records
) -> Result[Outcome, Malformed]:
    matched = named(scanned.report, items=scanned.items, records=records)
    if isinstance(matched, Err):
        return matched
    return Ok(
        value=judged(matched.value, scanned=scanned, exceptions=exceptions)
    )


def judged(
    found: Sequence[Match], *, scanned: Scanned, exceptions: Exceptions
) -> Outcome:
    stale = stale_exceptions(
        FrozenList(
            entry
            for entry in exceptions.entries
            if entry.rule in scanned.rules
            and any(matches(path, glob=entry.path) for path in scanned.files)
        ),
        found=FrozenList(
            Finding(path=match.path, rule=match.rule, item=match.item)
            for match in found
        ),
    )
    return reported(
        FrozenList(
            values.Finding(
                rule=match.rule,
                message=match.message,
                path=match.path,
                line=match.line,
            )
            for match in found
            if not exceptions.covers(
                match.rule, path=match.path, item=match.item
            )
        ),
        stale=stale,
    )
