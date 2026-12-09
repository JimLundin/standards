from dataclasses import dataclass, field
from itertools import islice
from pathlib import PurePosixPath
from typing import Final, TypedDict, final
lazy from collections.abc import Iterator, Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedSet

from checks.base.schema import Malformed, Recoverable, TomlValue
from checks.base.values import Outcome, summarized
from checks.plan.suites import (
    NAME,
    STRINGS,
    SUITES,
    texts,
    unknown_keys,
    unknown_problem,
)
from checks.rules.repository import part_coverage
from checks.rules.repository.part_coverage import Gated
lazy from checks.base.exceptions import Exceptions
lazy from checks.plan.selection import Mode

PART_KEYS: Final = FrozenOrderedSet(("language", "path", "checks"))
PART_KEY_NAMES: Final = ", ".join(f"`{key}`" for key in PART_KEYS)


@final
@dataclass(frozen=True, slots=True)
class Part:
    language: str
    path: str
    checks: FrozenList[str] = field(default_factory=FrozenList)


@final
@dataclass(frozen=True, slots=True)
class Parts:
    entries: FrozenList[Part]
    problems: FrozenList[str]


class PartFields(TypedDict, total=False, extra_items=TomlValue):
    language: Recoverable[str]
    path: Recoverable[str]
    checks: Recoverable[Sequence[str]]


class PartDocument(TypedDict, total=False, extra_items=TomlValue):
    part: Sequence[Recoverable[PartFields]]


def relative(path: str | None) -> bool:
    if path is None:
        return False
    pure = PurePosixPath(path)
    return (
        not pure.is_absolute()
        and ".." not in pure.parts
        and "\\" not in path
        and str(pure) == path
    )


def path_problems(where: str, path: str | None) -> Iterator[str]:
    if not relative(path):
        yield (
            f"{where} has no relative folder in `path`; fix: set `path` to the"
            ' folder of the part from the root, such as `path = "checks"`,'
            ' or `"."` for the root'
        )


def language_problems(
    where: str, language: str | None, languages: Sequence[str]
) -> Iterator[str]:
    if language in languages:
        return
    names = " or ".join(f"`{name}`" for name in languages)
    yield f"{where} has no known language; fix: set `language` to {names}"


def names(value: Sequence[str] | None) -> bool:
    found = texts(value)
    return found is not None and all(NAME.fullmatch(name) for name in found)


def list_problems(where: str, fields: PartFields) -> Iterator[str]:
    if not names(fields.get("checks", ())):
        yield (
            f"{where} checks {STRINGS} of lowercase letters, digits and -,"
            ' such as `checks = ["doc-links"]`'
        )


def part_problems(
    where: str, fields: PartFields, languages: Sequence[str]
) -> Iterator[str]:
    if unknown := unknown_keys(fields, PART_KEYS):
        yield unknown_problem(where, unknown, PART_KEY_NAMES)
        return
    yield from language_problems(where, fields.get("language"), languages)
    yield from path_problems(where, fields.get("path"))
    yield from list_problems(where, fields)


def parse_part(fields: PartFields) -> Part:
    return Part(
        str(fields.get("language")),
        str(fields.get("path")),
        texts(fields.get("checks")) or FrozenList(),
    )


def load(
    document: PartDocument | Malformed | None, languages: Sequence[str]
) -> Parts:
    if isinstance(document, Malformed):
        problem = f"{SUITES}: {document.message}; fix: correct the TOML there"
        return Parts(FrozenList(), FrozenList((problem,)))
    data = document if document is not None else PartDocument()
    entries = FrozenList(
        entry or PartFields() for entry in data.get("part", ())
    )
    found = FrozenList(
        (fields, entry_problems(index, fields, entries, languages))
        for index, fields in enumerate(entries)
    )
    return Parts(
        FrozenList(
            parse_part(fields) for fields, problems in found if not problems
        ),
        FrozenList(problem for _, problems in found for problem in problems),
    )


def entry_problems(
    index: int,
    fields: PartFields,
    entries: Sequence[PartFields],
    languages: Sequence[str],
) -> FrozenList[str]:
    where = f"{SUITES}: part {index + 1}"
    earlier = FrozenList(
        str(entry.get("path")) for entry in islice(entries, index)
    )
    repeated = (
        f"{where} repeats the path `{fields.get('path')}`; fix: declare each"
        " folder once"
    )
    return FrozenList((
        *part_problems(where, fields, languages),
        *((repeated,) if fields.get("path") in earlier else ()),
    ))


def coverage(
    loaded: Parts, paths: Sequence[str], exceptions: Exceptions
) -> Outcome:
    if loaded.problems:
        return summarized(loaded.problems)
    if not loaded.entries:
        return summarized(FrozenList(), "No parts declared")
    return part_coverage.checked(
        paths,
        FrozenList(
            Gated(part.language, part.path)
            for part in loaded.entries
            if not part.checks
        ),
        exceptions,
    )


RERUN: Final = (
    "checks verify: a check has no pass; fix: run `checks run` on this tree"
    " and push"
)


def failures(mode: Mode, statuses: Mapping[str, int]) -> FrozenList[str]:
    failed = FrozenList(path for path, status in statuses.items() if status)
    if not failed:
        return FrozenList()
    told = f"checks {mode}: failed in {', '.join(failed)}"
    return FrozenList((told, *((RERUN,) if mode == "verify" else ())))
