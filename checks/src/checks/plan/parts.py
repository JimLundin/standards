from dataclasses import field
from itertools import chain
from pathlib import PurePosixPath
from typing import Final, TypedDict, final
lazy from collections.abc import Iterator, Mapping, Sequence

from standards_runtime.collections import FrozenList, FrozenOrderedSet
from standards_runtime.records import record
from standards_runtime.results import Err, Result

from checks.base.schema import Malformed, Recoverable, TomlValue
from checks.base.values import Outcome, summarized
from checks.plan.command_checks import (
    CHECKS_TOML,
    NAME,
    STRINGS,
    texts,
    unknown_keys,
    unknown_problem,
)
from checks.rules.repository import part_coverage
from checks.rules.repository.part_coverage import Covering
lazy from checks.base.exceptions import Exceptions
lazy from checks.plan.selection import Mode

PART_KEYS: Final = FrozenOrderedSet(("language", "path", "checks"))
PART_KEY_NAMES: Final = ", ".join(f"`{key}`" for key in PART_KEYS)


@final
@record
class Part:
    language: str
    path: str
    checks: FrozenList[str] = field(default_factory=FrozenList)


@final
@record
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


def path_problems(where: str, *, path: str | None) -> Iterator[str]:
    if not relative(path):
        yield (
            f"{where} has no relative folder in `path`; fix: set `path` to the"
            ' folder of the part from the root, such as `path = "checks"`,'
            ' or `"."` for the root'
        )


def language_problems(
    where: str, *, language: str | None, languages: Sequence[str]
) -> Iterator[str]:
    if language in languages:
        return
    names = " or ".join(f"`{name}`" for name in languages)
    yield f"{where} has no known language; fix: set `language` to {names}"


def names(value: Sequence[str] | None) -> bool:
    found = texts(value)
    return found is not None and all(NAME.fullmatch(name) for name in found)


def list_problems(where: str, *, fields: PartFields) -> Iterator[str]:
    if not names(fields.get("checks", ())):
        yield (
            f"{where} checks {STRINGS} of lowercase letters, digits and -,"
            ' such as `checks = ["doc-links"]`'
        )


def part_problems(
    where: str, *, fields: PartFields, languages: Sequence[str]
) -> Iterator[str]:
    if unknown := unknown_keys(fields, known=PART_KEYS):
        yield unknown_problem(where, unknown=unknown, known=PART_KEY_NAMES)
        return
    yield from language_problems(
        where, language=fields.get("language"), languages=languages
    )
    yield from path_problems(where, path=fields.get("path"))
    yield from list_problems(where, fields=fields)


def parse_part(fields: PartFields) -> Part:
    return Part(
        language=str(fields.get("language")),
        path=str(fields.get("path")),
        checks=texts(fields.get("checks")) or FrozenList(),
    )


def entry_problems(
    index: int,
    *,
    fields: PartFields,
    earlier: Sequence[str],
    languages: Sequence[str],
) -> FrozenList[str]:
    where = f"{CHECKS_TOML}: part {index + 1}"
    repeat = (
        f"{where} repeats the path `{fields.get('path')}`; fix:"
        " declare each folder once"
    )
    return FrozenList((
        *part_problems(where, fields=fields, languages=languages),
        *((repeat,) if fields.get("path") in earlier else ()),
    ))


def load(
    document: Result[PartDocument, Malformed] | None,
    *,
    languages: Sequence[str],
) -> Parts:
    if isinstance(document, Err):
        problem = f"{CHECKS_TOML}: {document.error.message}; fix: correct the TOML there"
        return Parts(entries=FrozenList(), problems=FrozenList((problem,)))
    data = document.value if document is not None else PartDocument()
    entries = FrozenList(
        entry or PartFields() for entry in data.get("part", ())
    )
    paths = FrozenList(str(fields.get("path")) for fields in entries)
    checked = FrozenList(
        (
            fields,
            entry_problems(
                index, fields=fields, earlier=paths[:index], languages=languages
            ),
        )
        for index, fields in enumerate(entries)
    )
    return Parts(
        entries=FrozenList(
            parse_part(fields) for fields, found in checked if not found
        ),
        problems=FrozenList(chain.from_iterable(found for _, found in checked)),
    )


def coverage(
    loaded: Parts, *, paths: Mapping[str, str], exceptions: Exceptions
) -> Outcome:
    if loaded.problems:
        return summarized(loaded.problems)
    if not loaded.entries:
        return summarized(FrozenList(), passing="No parts declared")
    return part_coverage.checked(
        paths,
        parts=FrozenList(
            Covering(language=part.language, path=part.path)
            for part in loaded.entries
            if not part.checks
        ),
        exceptions=exceptions,
    )


RERUN: Final = (
    "checks verify: a check has no pass; fix: run `checks run` on this tree"
    " and push"
)


def failures(mode: Mode, *, statuses: Mapping[str, int]) -> FrozenList[str]:
    failed = FrozenList(path for path, status in statuses.items() if status)
    if not failed:
        return FrozenList()
    told = f"checks {mode}: failed in {', '.join(failed)}"
    return FrozenList((told, *((RERUN,) if mode == "verify" else ())))
